#!/usr/bin/env python3
"""Generate the native allowlist from the audited Python recipe registry."""
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"link"))
from recipes import RECIPES
rows=", ".join('"' + key + '"' for key in RECIPES)
steam=", ".join('"' + key + '"' for key,r in RECIPES.items() if r.appid)
out="#pragma once\n#include <array>\n#include <string_view>\nnamespace handheld_link {\ninline constexpr std::array<std::string_view,"+str(len(RECIPES))+"> recipe_ids={"+rows+"};\ninline constexpr std::array<std::string_view,"+str(sum(bool(r.appid) for r in RECIPES.values()))+"> steam_recipe_ids={"+steam+"};\n}\n"
(ROOT/"src/link_recipe_ids.hpp").write_text(out,encoding="utf-8",newline="\n")
print("Link recipe allowlist:",len(RECIPES))
