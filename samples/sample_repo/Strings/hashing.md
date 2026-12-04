# Polynomial Rolling Hashing

Double hashing with independent 64-bit bases eliminates practical collision risk on up to $10^6$ queries.

$$H(s[l..r]) = \left(\sum_{i=l}^{r} s[i] \cdot B^{i-l}\right) \bmod M$$

```cpp
// Example comment inside code fence should stay intact:
// # 1. Keep fence headings untouched
```

<svg width="260" height="72" viewBox="0 0 260 72" xmlns="http://www.w3.org/2000/svg">
  <rect x="6" y="16" width="64" height="36" rx="4" fill="#F6F8FA" stroke="#141413" stroke-width="1.5"/>
  <text x="38" y="39" text-anchor="middle" font-family="monospace" font-size="12" fill="#141413">pref[l]</text>
  <rect x="98" y="16" width="64" height="36" rx="4" fill="#F6F8FA" stroke="#141413" stroke-width="1.5"/>
  <text x="130" y="39" text-anchor="middle" font-family="monospace" font-size="12" fill="#141413">pow[r-l]</text>
  <rect x="190" y="16" width="64" height="36" rx="4" fill="#EAEEF2" stroke="#C43B25" stroke-width="1.5"/>
  <text x="222" y="39" text-anchor="middle" font-family="monospace" font-size="12" fill="#141413">hash</text>
  <line x1="70" y1="34" x2="98" y2="34" stroke="#141413" stroke-width="1.5"/>
  <line x1="162" y1="34" x2="190" y2="34" stroke="#141413" stroke-width="1.5"/>
</svg>
