# View States Matrix — Phase 1

Every view x every state. GAS must implement visual treatment for each cell.

## Dashboard

| State | Trigger | Summary Cards | Needs Attention | App Search | Insights | Activity |
|-------|---------|--------------|-----------------|------------|----------|----------|
| **Loading** | Initial fetch | Rectangular skeleton + shimmer | 3 row skeletons | 5 row skeletons + disabled filters | Chart-shaped skeleton | 5 item skeletons |
| **Populated** | Data returned | Numbers + subtitles + sparkline | Item rows with action buttons | Filter bar + results table | Charts with data | Event feed |
| **Empty** | Zero applications | All show 0, lint shows "—" | "All clear" with check icon | "No applications yet" | "No data yet" per chart | "No recent activity" |
| **Error** | Server unreachable | Grayed cached values OR "Unable to connect" | Hidden | Hidden | Hidden | Hidden |
| **Refreshing** | Refresh click / SSE | Thin progress bar at top; cards update with count-up animation | Items may add/remove with animation | Table rows update | Charts re-animate | New items prepend with fade-in |

## Sidebar

| State | Trigger | Visual |
|-------|---------|--------|
| **Expanded** | Default / user preference | 240px, icon + label |
| **Collapsed** | Toggle click or window < 900px | 64px, icon only, hover tooltip |
| **Active item** | Current view | Left blue border + lighter bg |
| **Hover item** | Mouse hover | Subtle bg lighten |
| **Server online** | GET /status succeeds | Green dot, "Server Online", uptime |
| **Server offline** | GET /status fails | Red dot, "Server Offline" |
| **Server checking** | First load / reconnecting | Gray dot, "Checking..." |

## Pipeline (Phase 1: visual shell only)

| State | Visual |
|-------|--------|
| **Default** | Application list (left) + detail (right) with mock data from Round 1 |
| **Empty** | "Capture your first job description" (same as Dashboard empty) |

## Atoms (Phase 1: placeholder)

| State | Visual |
|-------|--------|
| **Default** | View title + "Coming soon" or tab structure shell with empty content |

## Quality Lab (Phase 1: placeholder)

| State | Visual |
|-------|--------|
| **Default** | View title + "Coming soon" or placeholder |

## Settings (Phase 1: placeholder)

| State | Visual |
|-------|--------|
| **Default** | View title + "Coming soon" or placeholder |
