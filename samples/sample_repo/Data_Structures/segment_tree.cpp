#pragma once
#include <vector>

// Lazy Segment Tree supporting range addition and range sum queries.
// Time: O(N) build, O(log N) query/update. Space: O(4N).
struct LazySegTree {
    int n;
    std::vector<long long> tree, lazy;

    explicit LazySegTree(int n) : n(n), tree(4 * n, 0), lazy(4 * n, 0) {}

    void push(int v, int tl, int tr) {
        if (lazy[v] == 0 || tl == tr) return;
        int tm = (tl + tr) / 2;
        tree[2 * v] += lazy[v] * (tm - tl + 1);
        tree[2 * v + 1] += lazy[v] * (tr - tm);
        lazy[2 * v] += lazy[v];
        lazy[2 * v + 1] += lazy[v];
        lazy[v] = 0;
    }

    void update(int v, int tl, int tr, int l, int r, long long add) {
        if (l > r) return;
        if (l == tl && r == tr) {
            tree[v] += add * (tr - tl + 1);
            lazy[v] += add;
            return;
        }
        push(v, tl, tr);
        int tm = (tl + tr) / 2;
        update(2 * v, tl, tm, l, std::min(r, tm), add);
        update(2 * v + 1, tm + 1, tr, std::max(l, tm + 1), r, add);
        tree[v] = tree[2 * v] + tree[2 * v + 1];
    }

    long long query(int v, int tl, int tr, int l, int r) {
        if (l > r) return 0;
        if (l == tl && r == tr) return tree[v];
        push(v, tl, tr);
        int tm = (tl + tr) / 2;
        return query(2 * v, tl, tm, l, std::min(r, tm)) +
               query(2 * v + 1, tm + 1, tr, std::max(l, tm + 1), r);
    }
};
