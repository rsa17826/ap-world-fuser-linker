#!/home/nyix/projects/MultiworldGG/.venv/bin/python
#!/usr/bin/env python3

import importlib
import os
import re
import sys


ARCHIPELAGO = os.environ["AP_SOURCE_DIR"]
WORLDS_DIR = os.path.join(ARCHIPELAGO, "worlds")


def yaml_value(value):
  """Convert Archipelago option defaults into YAML-safe values."""
  if isinstance(value, (set, frozenset)):
    return sorted(yaml_value(v) for v in value)

  if isinstance(value, dict):
    return {yaml_value(k): yaml_value(v) for k, v in value.items()}

  if isinstance(value, (list, tuple)):
    return [yaml_value(v) for v in value]

  # Most Archipelago option defaults are ints, strings, bools, etc.
  # If an option contains an Enum-like value, use its value.
  if hasattr(value, "value"):
    return yaml_value(value.value)

  return value


def main():
  sys.path.insert(0, ARCHIPELAGO)

  import yaml
  from worlds import AutoWorldRegister, ensure_worlds_loaded

  ensure_worlds_loaded(write_launcher_cache=False)

  assert AutoWorldRegister.world_types, "no worlds registered"
  os.makedirs("players", exist_ok=True)

  for game, world_type in AutoWorldRegister.world_types.items():
    defaults = {}
    for option_name, option in world_type.options_dataclass.type_hints.items():
      defaults[option_name] = yaml_value(option.default)

    output = {
      "name": "p{NUMBER}",
      "game": world_type.game,
      world_type.game: defaults,
    }

    filename = re.sub(r"[^a-zA-Z0-9\-]", "", world_type.game) + ".yaml"
    with open(os.path.join("players", filename), "w") as f:
      yaml.safe_dump(
        output,
        f,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
      )



if __name__ == "__main__":
  main()
