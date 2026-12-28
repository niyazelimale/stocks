# `rlnarayanan` PostgreSQL Tracker

Stores all tracked calls, market price snapshots, and thematic watchlists from
`@rlnarayanan` in a local PostgreSQL database (`rlnarayanan_tracker`).

## Files
- `schema.sql` — Tables (`calls`, `price_snapshots`, `watchlist_themes`) and the
  computed `v_calls_summary` view (`return_pct`, `upside_remaining_pct`,
  `risk_pct`, `reward_pct`, `risk_reward_ratio`, `position_state`, `days_since_call`).
- `seed.sql` — Idempotent `INSERT ... ON CONFLICT DO UPDATE` seed containing all
  tracked calls through Dec 24, 2026 (`NIFTYBEES`), Dec 24 NSE close snapshots,
  and the 34-stock India–EU FTA watchlist.

## Useful Queries

```bash
# Active NSE calls with live metrics
/opt/homebrew/opt/postgresql@17/bin/psql -d rlnarayanan_tracker -c "
  SELECT symbol, action, call_date, entry_mid, stop_loss, implied_target_low,
         latest_close, return_pct, risk_reward_ratio, position_state
  FROM v_calls_summary
  WHERE exchange = 'NSE'
  ORDER BY call_date DESC;
"

# India-EU FTA watchlist by tier
/opt/homebrew/opt/postgresql@17/bin/psql -d rlnarayanan_tracker -c "
  SELECT tier, sector, symbol, notes
  FROM watchlist_themes
  ORDER BY tier, sector, symbol;
"
```

## Re-seed / Reload

```bash
/opt/homebrew/opt/postgresql@17/bin/psql -d rlnarayanan_tracker -f db/schema.sql -f db/seed.sql
```
