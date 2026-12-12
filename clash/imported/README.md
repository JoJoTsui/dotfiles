# Imported rule buckets

Generated from the active subscription by `../generate-imported-rules.py`.
Regenerate after a subscription update:

```bash
python3 clash/generate-imported-rules.py
python3 clash/generate-imported-rules.py --check
```

`--check` compares the current rules and source identity without writing files.
Rules reference stable bucket names, such as `RULE-SET,ai,...`.

Keep `media.yaml` unwired. Streaming unlock works through the subscription's
🎬媒体解锁 group, which knows which nodes unlock the service. Automatic selection
broke Netflix in the earlier setup.

The subscription's DIRECT group is deliberately not imported: mainland direct
routing comes from `GEOIP,CN` and the Loyalsoldier direct lists, which cover
far more than one snapshot.

The generator reads local profile files. The published files contain the source
name and UID and selected domain suffixes. Keep the original profiles private.
