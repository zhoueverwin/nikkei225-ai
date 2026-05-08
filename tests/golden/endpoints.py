"""API endpoints to snapshot.

Each entry: (method, path_template, query_params).
Path templates may contain {code} which is replaced with each test code.
GET-only — no state-changing endpoints in the snapshot suite.
"""

# Canonical test codes — diverse sectors + sizes for coverage
TEST_CODES = [
    "7203",  # Toyota — large auto
    "9984",  # SoftBank Group — heavy news, foreign exposure
    "6758",  # Sony — tech/entertainment
    "8306",  # MUFG — banking
    "4063",  # Shin-Etsu Chemical — chemicals
    "9433",  # KDDI — telecom
    "4502",  # Takeda Pharmaceutical — pharma
    "7011",  # Mitsubishi Heavy — industrials
]

# Endpoints that don't require a stock code
GLOBAL_ENDPOINTS = [
    ("GET", "/api/market", {}),
    ("GET", "/api/market/treemap", {}),
    ("GET", "/api/market/gpif", {}),
    ("GET", "/api/index/^N225", {}),
    ("GET", "/api/index/^N225/breadth", {}),
    ("GET", "/api/index/^N225/correlations", {}),
    ("GET", "/api/index/^N225/flows", {}),
    ("GET", "/api/index/^N225/insights", {}),
    ("GET", "/api/earnings", {}),
    ("GET", "/api/calendar", {}),
    ("GET", "/api/heatmap", {}),
    ("GET", "/api/disclosures", {}),
    ("GET", "/api/premium", {}),
    ("GET", "/api/watchlist", {}),
    ("GET", "/api/search", {"q": "トヨタ"}),
    ("GET", "/api/search", {"q": "9984"}),
]

# Per-code endpoints — applied for each TEST_CODES entry
PER_CODE_ENDPOINTS = [
    ("GET", "/api/report/{code}", {}),
    ("GET", "/api/company/{code}/business-overview", {}),
    ("GET", "/api/news/{code}", {}),
    ("GET", "/api/disclosures", {"code": "{code}"}),
    ("GET", "/api/share/{code}", {}),
    ("GET", "/api/agents/rapid-rating/{code}", {}),
    ("GET", "/api/agents/deep-research/{code}/exists", {}),
    ("GET", "/api/agents/runs/{code}/active", {}),
    ("GET", "/api/agents/report/{code}", {}),
]


def expand() -> list[tuple[str, str, dict, str]]:
    """Yield (method, path, params, snapshot_name) for every endpoint × code combo."""
    out: list[tuple[str, str, dict, str]] = []

    for method, path, params in GLOBAL_ENDPOINTS:
        name = _slugify(method, path, params)
        out.append((method, path, params, name))

    for code in TEST_CODES:
        for method, path, params in PER_CODE_ENDPOINTS:
            real_path = path.replace("{code}", code)
            real_params = {
                k: v.replace("{code}", code) if isinstance(v, str) else v
                for k, v in params.items()
            }
            name = _slugify(method, real_path, real_params)
            out.append((method, real_path, real_params, name))

    return out


def _slugify(method: str, path: str, params: dict) -> str:
    """Generate a filesystem-safe snapshot name from method + path + params."""
    slug = path.lstrip("/").replace("/", "_").replace("^", "").replace("{", "").replace("}", "")
    if params:
        param_str = "_".join(f"{k}={v}" for k, v in sorted(params.items()))
        slug = f"{slug}__{param_str}"
    return f"{method}_{slug}"
