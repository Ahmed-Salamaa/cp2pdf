#include <limits>
#include <queue>
#include <utility>
#include <vector>

// Single-source shortest paths on non-negative weighted graphs.
// Time: O((V + E) log V)
std::vector<long long> dijkstra(
    int src,
    const std::vector<std::vector<std::pair<int, long long>>>& adj,
    std::vector<int>& parent
) {
    const long long INF = std::numeric_limits<long long>::max() / 4;
    int n = static_cast<int>(adj.size());
    std::vector<long long> dist(n, INF);
    parent.assign(n, -1);

    using State = std::pair<long long, int>;
    std::priority_queue<State, std::vector<State>, std::greater<State>> pq;
    dist[src] = 0;
    pq.push({0, src});

    while (!pq.empty()) {
        auto [d, u] = pq.top();
        pq.pop();
        if (d != dist[u]) continue;
        for (auto [v, w] : adj[u]) {
            if (dist[u] + w < dist[v]) {
                dist[v] = dist[u] + w;
                parent[v] = u;
                pq.push({dist[v], v});
            }
        }
    }
    return dist;
}
