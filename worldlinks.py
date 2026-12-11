#!/usr/bin/env python3
"""
worldlinks: FUSE passthrough that shows one real copy of some files inside every world folder.

Config file (worldlinks.conf):
    base:~/projects/MultiworldGG/worlds/
    store:~/.worldlinks/store/
    links:components.py,__init__.py,items.py,locations.py,options.py,regions.py,rules.py,web_world.py,world.py

base  = the real worlds directory (the git working trees live here)
store = where the single real copy of each linked file lives
links = filenames that appear in every immediate subfolder of base

Usage:
    pip install fusepy
    python worldlinks.py worldlinks.conf /path/to/mountpoint

Work (and run git) inside the mountpoint. Writes to any linked file go to
store/<name>. Git's unlink + recreate on checkout/pull is turned into
"overwrite the store copy", so the file is never split into separate copies.

To mount over the real directory, first bind it elsewhere, e.g.
    mkdir ~/.worlds_real && sudo mount --bind ~/projects/MultiworldGG/worlds ~/.worlds_real
and use ~/.worlds_real as base, with the original path as the mountpoint.
"""

import errno
import os
import shutil
import sys
from fuse import FUSE, FuseOSError, Operations


def parse_conf(path):
  conf = {}
  with open(path) as f:
    for line in f:
      line = line.strip()
      if not line or line.startswith("#"):
        continue
      key, value = line.split(":", 1)
      conf[key.strip()] = value.strip()


  base = os.path.realpath(os.path.expanduser(conf["base"]))
  store = os.path.realpath(os.path.expanduser(conf["store"]))
  links = [n.strip() for n in conf["links"].split(",") if n.strip()]
  return base, store, links


class WorldLinks(Operations):
  def __init__(self, base, store, links):
    self.base = base
    self.store = store
    self.links = set(links)
    self.gone = set() # linked virtual paths that git unlinked and has not recreated yet
    os.makedirs(store, exist_ok=True)
    self.seed(links)

  def seed(self, links):
    # first existing copy found becomes the canonical one; missing everywhere is an error
    for name in links:
      dst = os.path.join(self.store, name)
      if os.path.exists(dst):
        continue

      for w in self.world_dirs():
        src = os.path.join(self.base, w, name)
        if os.path.isfile(src):
          shutil.copy2(src, dst)
          break

      else:
        raise FileNotFoundError(f"no copy of {name} in store or any world folder")



  def world_dirs(self):
    return [d for d in os.listdir(self.base) if not d.startswith((".", "_", "mathquest", "generic", "logic_test")) and os.path.isdir(os.path.join(self.base, d))]

  def is_link(self, path):
    parts = path.strip("/").split("/")
    return len(parts) == 2 and parts[1] in self.links and parts[0] in self.world_dirs()

  def full(self, path):
    if self.is_link(path):
      return os.path.join(self.store, path.strip("/").split("/")[1])

    return os.path.join(self.base, path.lstrip("/"))

  # ---- metadata ----
  def getattr(self, path, fh=None):
    if path in self.gone:
      raise FuseOSError(errno.ENOENT)

    st = os.lstat(self.full(path))
    return {k: getattr(st, k) for k in ("st_atime", "st_ctime", "st_gid", "st_mode", "st_mtime", "st_nlink", "st_size", "st_uid")}

  def readdir(self, path, fh):
    names = set(os.listdir(self.full(path)))
    parts = path.strip("/").split("/")
    if len(parts) == 1 and parts[0] in self.world_dirs():
      names |= self.links

    prefix = path.rstrip("/") + "/"
    names = {n for n in names if prefix + n not in self.gone}
    return [".", ".."] + sorted(names)

  def access(self, path, mode):
    if not os.access(self.full(path), mode):
      raise FuseOSError(errno.EACCES)


  def chmod(self, path, mode):
    os.chmod(self.full(path), mode)

  def chown(self, path, uid, gid):
    os.chown(self.full(path), uid, gid)

  def utimens(self, path, times=None):
    os.utime(self.full(path), times)

  def readlink(self, path):
    return os.readlink(self.full(path))

  def statfs(self, path):
    s = os.statvfs(self.full(path))
    return {k: getattr(s, k) for k in ("f_bavail", "f_bfree", "f_blocks", "f_bsize", "f_favail", "f_ffree", "f_files", "f_flag", "f_frsize", "f_namemax")}

  # ---- namespace ----
  def mkdir(self, path, mode):
    os.mkdir(self.full(path), mode)

  def rmdir(self, path):
    os.rmdir(self.full(path))

  def symlink(self, name, target):
    os.symlink(target, self.full(name))

  def link(self, target, name):
    os.link(self.full(name), self.full(target))

  def unlink(self, path):
    if self.is_link(path):
      self.gone.add(path) # keep the store copy; hide it until recreated
      return

    os.unlink(self.full(path))

  def rename(self, old, new):
    if self.is_link(old):
      raise FuseOSError(errno.EPERM)

    if self.is_link(new):
      shutil.copyfile(self.full(old), self.full(new)) # git temp-file-then-rename lands in the store
      os.unlink(self.full(old))
      self.gone.discard(new)
      return

    os.rename(self.full(old), self.full(new))

  # ---- files ----
  def create(self, path, mode, fi=None):
    if self.is_link(path):
      self.gone.discard(path)
      return os.open(self.full(path), os.O_WRONLY | os.O_TRUNC, mode)

    return os.open(self.full(path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)

  def open(self, path, flags):
    return os.open(self.full(path), flags)

  def read(self, path, length, offset, fh):
    os.lseek(fh, offset, os.SEEK_SET)
    return os.read(fh, length)

  def write(self, path, data, offset, fh):
    os.lseek(fh, offset, os.SEEK_SET)
    return os.write(fh, data)

  def truncate(self, path, length, fh=None):
    with open(self.full(path), "r+b") as f:
      f.truncate(length)


  def flush(self, path, fh):
    os.fsync(fh)

  def release(self, path, fh):
    os.close(fh)

  def fsync(self, path, datasync, fh):
    os.fsync(fh)


import subprocess

if __name__ == "__main__":
  conf_path, mountpoint = sys.argv[1], sys.argv[2]
  base, store, links = parse_conf(conf_path)
  if not os.path.isdir(base):
    raise FileNotFoundError(f"base directory does not exist: {base}")

  FUSE(
    WorldLinks(base, store, links),
    mountpoint,
    foreground=True,
    nothreads=True,
    allow_other=False,
  )
