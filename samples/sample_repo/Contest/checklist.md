# Contest Debugging Checklist

| Check | Symptom Caught | Fix |
|---|---|---|
| `int` vs `long long` | Silent overflow above $2\times 10^9$ | `#define int long long` or `1LL` |
| `0`-indexed vs `1`-indexed | Off-by-one WA on sample 2 | Assert bounds before submit |
| `INF` addition | `INF + w` wraps signed 64-bit | Use `LLONG_MAX / 4` |
| Multitest reset | Stale globals on test 2+ | Clear `adj` and `vis` per case |
