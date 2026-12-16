#!/usr/bin/env python3
"""Usage: textures.py <woka.json>: prints a mongosh command that loads WorkAdventure's default wokas into the admin."""
import json, sys
wokas = json.load(open(sys.argv[1]))
docs = [{"waId": t["id"], "layer": layer, "url": t["url"], "tags": []}
        for layer, part in wokas.items() for c in part["collections"] for t in c["textures"]]
print("db.textures.deleteMany({}); db.textures.insertMany(" + json.dumps(docs) + "); print(db.textures.countDocuments())")
