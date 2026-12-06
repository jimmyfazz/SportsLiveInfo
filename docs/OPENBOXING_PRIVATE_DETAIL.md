# Open Boxing private bout-detail extension

**Status:** work in progress on `codex/highlightly-sli`. SLI is an internal sports-data component of the same privately owned KIPTV app, so this optional `boxing_detail` object is available on the private SLI-to-KIPTV path. It is not part of the public `sli/1.x` schema; public/third-party output remains blocked while data rights are unresolved.

```json
{
  "source": "Open Boxing",
  "weight_class": "Heavyweight",
  "weight_limit_lb": "200+",
  "scheduled_rounds": 12,
  "titles_at_stake": [
    {"organization": "WBC", "weight_class": "Heavyweight", "active": true}
  ],
  "location": {
    "venue": "Example Arena",
    "locality": "Example City",
    "country": "England",
    "latitude": 51.5,
    "longitude": -0.12
  },
  "boxers": [
    {"name": "Example Champion", "champion_id": "232", "born": "1942-01-01"}
  ],
  "profile_history_scope": "world_title_bouts_only",
  "profiles": [
    {
      "source": "Open Boxing",
      "champion_id": "232",
      "name": "Example Champion",
      "request_succeeded": true,
      "available": true,
      "record_scope": "world_title_bouts_only",
      "record": {"wins": 12, "losses": 2, "draws": 0, "no_contests": 0},
      "recorded_results": 14,
      "recent_bouts": [
        {"date": "2026-01-01", "opponent": "Example Opponent", "outcome": "win", "method": "KO", "rounds": 8}
      ],
      "reigns": [
        {"current": true, "begins": "2025-01-01", "weight_class": "Heavyweight", "organization": "WBC"}
      ],
      "checked_at": "2026-12-06T12:34:56Z"
    }
  ]
}
```

Values above are illustrative, not captured data. The scheduled-bout response supplies the bout facts. Profile hydration is cache-first, limited to two calls per UTC day under the existing four-call Open Boxing source cap, and prioritizes upcoming heavyweight bouts. It is attempted only for fighters with a source `championId`; absence of that ID means SLI cannot query a profile for that boxer. A successful profile with `available: false` returned no usable world-title bouts. `request_succeeded: false` means the lookup failed; it does not assert that the fighter has no history. The record and recent form cover only world-title bouts, not a full professional record.

`start_precision: date_only` remains authoritative for the bout: the API does not provide a confirmed ring-walk time here. The extension does not assert PPV status, broadcaster, main-card billing, venue capacity, or non-title fight history. No value should be inferred when the source omits it.

The Open Boxing API documents these endpoints but does not state a data licence on its API page. SLI therefore keeps these fields private and blocks Open Boxing rows from public output by default. The open-data description is not treated as redistribution permission. See [rights record](RIGHTS_RECORD.md) and [Open Boxing API documentation](https://openboxing.org/api/).
