"""iNaturalist and dataframe calculations, independent of Streamlit."""
from background import api_memo, ContextExecutor as ThreadPoolExecutor
from concurrent.futures import as_completed
from io import StringIO
import json
import logging
import math
import sys
import threading
import time
import pandas as pd
import requests
from shapely.geometry import Point, shape
from taxonomy import enrich_species_taxonomy, load_leaf_taxonomy, rank_id, rank_names

OBS_API = "https://api.inaturalist.org/v1/observations"
SPECIES_COUNTS_API = "https://api.inaturalist.org/v1/observations/species_counts"
TAXA_API = "https://api.inaturalist.org/v1/taxa"
TAXA_AUTOCOMPLETE_API = "https://api.inaturalist.org/v1/taxa/autocomplete"
MONTHS = {
    1: "januari", 2: "februari", 3: "maart", 4: "april",
    5: "mei", 6: "juni", 7: "juli", 8: "augustus",
    9: "september", 10: "oktober", 11: "november", 12: "december",
}
SPECIES_GROUPS = {
    "Alle soortgroepen": None,
    "Vogels": 3,
    "Zoogdieren": 40151,
    "Vissen": "47178,47273",  # Actinopterygii en Elasmobranchii
    "Bloemdieren": 47533,
    "Reptielen": 26036,
    "Amfibieën": 20978,
    "Dagvlinders": 47224,  # Papilionoidea
    "Nachtvlinders": 47157,  # Lepidoptera zonder Papilionoidea
    "Libellen": 47792,  # Odonata
    "Naaktslakken": 47113,  # Nudibranchia (zeenaaktslakken)
    "Insecten": 47158,
    "Spinachtigen": 47119,
    "Weekdieren": 47115,
    "Planten": 47126,
    "Schimmels": 47170,
}

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[logging.StreamHandler(sys.stdout)],
)
log = logging.getLogger("biodiversiteit-verkenner")
REQUEST_LOCK = threading.Lock()
LAST_REQUEST_AT = 0.0
MIN_REQUEST_INTERVAL = 1.02  # iNaturalist asks clients to remain near 60 requests/minute.
SPATIAL_RESULT_LIMIT = 9500
MAX_SPATIAL_DEPTH = 7


def minimal_payload(url, payload):
    """Keep only the API fields used by the explorer in durable page checkpoints."""
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise RuntimeError("iNaturalist gaf geen geldige resultatenpagina terug.")
    def photo(p):
        return {k: p.get(k) for k in ("medium_url", "url", "square_url")} if p else None
    def taxon(t, ancestors=True):
        if not t:
            return None
        keep = {k: t.get(k) for k in ("id", "rank", "name", "preferred_common_name", "ancestor_ids")}
        keep["default_photo"] = photo(t.get("default_photo"))
        if ancestors:
            keep["ancestors"] = [taxon(a, False) for a in t.get("ancestors") or []]
        return keep
    rows = []
    for item in payload["results"]:
        if url == OBS_API:
            rows.append({**{k: item.get(k) for k in ("id", "observed_on", "geojson")},
                         "taxon": taxon(item.get("taxon")),
                         "photos": [photo(p) for p in (item.get("photos") or [])[:1]]})
        elif url == SPECIES_COUNTS_API:
            rows.append({"count": item.get("count"), "taxon": taxon(item.get("taxon"))})
        else:
            rows.append(taxon(item))
    return {"results": rows, "total_results": payload.get("total_results", 0)}


def build_explore_params(year_range, selected_months, quality_value, group_label, selected_taxon):
    params = {
        "d1": f"{year_range[0]}-01-01",
        "d2": f"{year_range[1]}-12-31",
        "geo": "true",
        "locale": "en",
        "order_by": "observed_on",
        "order": "desc",
    }
    if quality_value:
        params["quality_grade"] = quality_value
    if selected_taxon:
        params["taxon_id"] = int(selected_taxon["id"])
    elif SPECIES_GROUPS[group_label]:
        params["taxon_id"] = SPECIES_GROUPS[group_label]
    if not selected_taxon and group_label == "Nachtvlinders":
        params["without_taxon_id"] = 47224
    if len(selected_months) < 12:
        params["month"] = ",".join(str(month) for month in selected_months)
    return params


def request_json(url, params, timeout=(10, 45)):
    return api_memo(url, params, lambda: _request_json(url, params, timeout))


def _request_json(url, params, timeout=(10, 45)):
    global LAST_REQUEST_AT
    last_error = None
    for attempt in range(4):
        try:
            with REQUEST_LOCK:
                wait = MIN_REQUEST_INTERVAL - (time.monotonic() - LAST_REQUEST_AT)
                if wait > 0:
                    time.sleep(wait)
                LAST_REQUEST_AT = time.monotonic()
            response = requests.get(
                url,
                params=params,
                timeout=timeout,
                headers={"User-Agent": "Biodiversiteit-Verkenner/1.0"},
            )
            if response.status_code == 429 or response.status_code >= 500:
                last_error = RuntimeError(f"HTTP {response.status_code}")
                time.sleep(0.8 * (2 ** attempt))
                continue
            response.raise_for_status()
            return minimal_payload(url, response.json())
        except Exception as exc:
            last_error = exc
            time.sleep(0.6 * (2 ** attempt))
    raise RuntimeError(f"iNaturalist kon niet worden bereikt: {last_error}")


def compact_photo(photo):
    if not photo:
        return ""
    return str(
        photo.get("medium_url")
        or photo.get("url")
        or photo.get("square_url")
        or ""
    ).replace("square", "medium")


def compact_taxon(taxon):
    taxon = taxon or {}
    ancestor_ids = []
    for item in taxon.get("ancestor_ids") or []:
        if isinstance(item, int) or (isinstance(item, str) and item.isdigit()):
            ancestor_ids.append(int(item))
    for item in taxon.get("ancestors") or []:
        tid = item.get("id") if isinstance(item, dict) else item
        if tid and str(tid).isdigit():
            ancestor_ids.append(int(tid))
    if taxon.get("id"):
        ancestor_ids.append(int(taxon["id"]))
    return {
        "id": taxon.get("id"),
        "rank": taxon.get("rank"),
        "name": taxon.get("name"),
        "preferred_common_name": taxon.get("preferred_common_name"),
        "ancestor_ids": list(dict.fromkeys(ancestor_ids)),
        "photo": compact_photo(taxon.get("default_photo")),
    }


def compact_observation(observation):
    photos = observation.get("photos") or []
    return {
        "id": observation.get("id"),
        "observed_on": observation.get("observed_on"),
        "geojson": observation.get("geojson"),
        "taxon": compact_taxon(observation.get("taxon")),
        "photo": compact_photo(photos[0]) if photos else "",
    }


def search_orders_and_families(query):
    query = (query or "").strip()
    if len(query) < 2:
        return []
    results_by_id = {}
    for locale in ("en", "nl"):
        payload = request_json(TAXA_AUTOCOMPLETE_API, {
            "q": query,
            "per_page": 30,
            "locale": locale,
        })
        for taxon in payload.get("results", []):
            if taxon.get("rank") not in {"order", "family"} or not taxon.get("id"):
                continue
            taxon_id = int(taxon["id"])
            if taxon_id in results_by_id:
                continue
            scientific = taxon.get("name") or ""
            common = (taxon.get("preferred_common_name") or "") if locale == "en" else ""
            title = f"{common} ({scientific})" if common and common != scientific else scientific
            results_by_id[taxon_id] = {
                "id": taxon_id,
                "rank": taxon.get("rank"),
                "label": title,
            }
    return sorted(
        results_by_id.values(),
        key=lambda item: (0 if item["rank"] == "order" else 1, item["label"].lower()),
    )


def split_bbox(bbox):
    south, west, north, east = bbox
    mid_lat = (south + north) / 2
    mid_lng = (west + east) / 2
    upper_south = math.nextafter(mid_lat, north)
    right_west = math.nextafter(mid_lng, east)
    return [
        (south, west, mid_lat, mid_lng),
        (south, right_west, mid_lat, east),
        (upper_south, west, north, mid_lng),
        (upper_south, right_west, north, east),
    ]


def fetch_observation_tile(base_params_tuple, bbox, depth=0):
    """Fetch one bbox, recursively splitting before iNaturalist's 10k ceiling."""
    base = dict(base_params_tuple)
    south, west, north, east = bbox
    params = dict(base)
    params.update({
        "swlat": south, "swlng": west, "nelat": north, "nelng": east,
        "page": 1, "per_page": 200,
    })
    first = request_json(OBS_API, params)
    total = int(first.get("total_results", 0) or 0)

    if total > 9500 and depth < 5:
        rows, api_total, truncated = [], 0, False
        for child in split_bbox(bbox):
            child_rows, child_total, child_truncated = fetch_observation_tile(
                base_params_tuple, child, depth + 1
            )
            rows.extend(child_rows)
            api_total += child_total
            truncated = truncated or child_truncated
        return rows, api_total, truncated

    page_count = min(50, max(1, math.ceil(min(total, 10000) / 200)))
    pages = {1: first.get("results", [])}

    def fetch_page(page):
        page_params = dict(params)
        page_params["page"] = page
        return page, request_json(OBS_API, page_params).get("results", [])

    if page_count > 1:
        with ThreadPoolExecutor(max_workers=min(4, page_count - 1)) as executor:
            futures = [executor.submit(fetch_page, page) for page in range(2, page_count + 1)]
            for future in as_completed(futures):
                page, results = future.result()
                pages[page] = results

    rows = [
        compact_observation(item)
        for page in range(1, page_count + 1)
        for item in pages.get(page, [])
    ]
    return rows, total, total > 10000


def fetch_area_species_count_tile(base_params_tuple, bbox, depth=0):
    """Fetch one species-count tile, splitting it before the API's 10k ceiling."""
    base = dict(base_params_tuple)
    south, west, north, east = bbox

    def fetch_page(page):
        params = dict(base)
        params.update({
            "swlat": south, "swlng": west, "nelat": north, "nelng": east,
            "page": page, "per_page": 500,
        })
        return request_json(SPECIES_COUNTS_API, params)

    first = fetch_page(1)
    total = int(first.get("total_results", 0) or 0)

    if total > SPATIAL_RESULT_LIMIT and depth < MAX_SPATIAL_DEPTH:
        child_results = [
            fetch_area_species_count_tile(base_params_tuple, child, depth + 1)
            for child in split_bbox(bbox)
        ]
        rows = [row for child_rows, _, _ in child_results for row in child_rows]
        return rows, sum(item[1] for item in child_results), any(item[2] for item in child_results)

    page_count = min(20, max(1, math.ceil(min(total, 10000) / 500)))
    pages = {1: first.get("results", [])}
    if page_count > 1:
        with ThreadPoolExecutor(max_workers=min(6, page_count - 1)) as executor:
            futures = {executor.submit(fetch_page, page): page for page in range(2, page_count + 1)}
            for future in as_completed(futures):
                pages[futures[future]] = future.result().get("results", [])
    raw_rows = [item for page in range(1, page_count + 1) for item in pages.get(page, [])]
    rows = [{
            "count": int(item.get("count") or 0),
            "taxon": compact_taxon(item.get("taxon")),
        } for item in raw_rows]
    return rows, total, total > 10000


def fetch_area_species_counts(base_params_tuple, bbox):
    """Fetch all species counts and merge spatial tiles by taxon ID."""
    rows, _, truncated = fetch_area_species_count_tile(base_params_tuple, bbox, 0)
    merged = {}
    unidentified = []
    for row in rows:
        taxon = row.get("taxon") or {}
        taxon_id = taxon.get("id")
        if not taxon_id:
            unidentified.append(row)
            continue
        taxon_id = int(taxon_id)
        if taxon_id not in merged:
            merged[taxon_id] = {"count": 0, "taxon": taxon}
        merged[taxon_id]["count"] += int(row.get("count") or 0)

    combined = sorted(
        [*merged.values(), *unidentified],
        key=lambda row: int(row.get("count") or 0),
        reverse=True,
    )
    return combined, len(combined), truncated


def fetch_taxa_by_ids(ids_tuple, locale="en"):
    ids = sorted({int(x) for x in ids_tuple if x})
    batches = [ids[i:i + 30] for i in range(0, len(ids), 30)]

    def fetch_batch(batch):
        payload = request_json(
            f"{TAXA_API}/" + ",".join(str(x) for x in batch),
            {"per_page": len(batch), "locale": locale},
        )
        out = {}
        for taxon in payload.get("results", []):
            if not taxon.get("id"):
                continue
            out[int(taxon["id"])] = {
                "id": int(taxon["id"]),
                "rank": taxon.get("rank"),
                "name": taxon.get("name"),
                "preferred_common_name": taxon.get("preferred_common_name"),
                "photo": compact_photo(taxon.get("default_photo")),
            }
        return out

    result = {}
    if batches:
        with ThreadPoolExecutor(max_workers=min(6, len(batches))) as executor:
            for future in as_completed([executor.submit(fetch_batch, batch) for batch in batches]):
                result.update(future.result())
    return result


def fetch_leaf_taxonomy(ids_tuple, locale="en"):
    """Reuse taxonomy on disk, including across areas and Streamlit sessions."""

    def fetch_batch(batch, batch_locale):
        payload = request_json(
            f"{TAXA_API}/" + ",".join(str(x) for x in batch),
            {"per_page": len(batch), "locale": batch_locale},
        )
        return [
            {
                **compact_taxon(taxon),
                "ancestors": [compact_taxon(ancestor) for ancestor in taxon.get("ancestors") or []],
            }
            for taxon in payload.get("results", []) if taxon.get("id")
        ]

    return load_leaf_taxonomy(ids_tuple, fetch_batch, locale)


def build_area_species(observations, geometry):
    polygon = shape(geometry)
    inside = {}
    ancestor_ids = set()

    for observation in observations:
        geo = observation.get("geojson") or {}
        coordinates = geo.get("coordinates") or []
        if len(coordinates) < 2 or not polygon.covers(Point(coordinates[0], coordinates[1])):
            continue
        oid = observation.get("id")
        if oid is not None:
            inside[int(oid)] = observation
        ancestor_ids.update(observation.get("taxon", {}).get("ancestor_ids") or [])

    lookup = fetch_taxa_by_ids(tuple(sorted(ancestor_ids)))
    grouped = {}
    for observation in inside.values():
        taxon = observation.get("taxon") or {}
        species_id = rank_id(taxon, lookup, "species")
        if not species_id:
            continue
        species = lookup.get(species_id, {})
        family_id = rank_id(taxon, lookup, "family")
        order_id = rank_id(taxon, lookup, "order")
        family_nl, family_scientific = rank_names(family_id, lookup)
        order_nl, order_scientific = rank_names(order_id, lookup)
        row = grouped.setdefault(species_id, {
            "species_id": species_id,
            "Engelse naam": species.get("preferred_common_name") or species.get("name") or taxon.get("preferred_common_name") or taxon.get("name"),
            "Wetenschappelijke naam": species.get("name") or taxon.get("name"),
            "Waarnemingen in gebied": 0,
            "Familie": family_nl or family_scientific or "Onbekend",
            "Familie wetenschappelijk": family_scientific or "Onbekend",
            "family_id": family_id,
            "Orde": order_nl or order_scientific or "Onbekend",
            "Orde wetenschappelijk": order_scientific or "Onbekend",
            "order_id": order_id,
            "Foto": species.get("photo") or taxon.get("photo") or observation.get("photo") or "",
            "iNaturalist": f"https://www.inaturalist.org/taxa/{species_id}",
        })
        row["Waarnemingen in gebied"] += 1
        if not row["Foto"]:
            row["Foto"] = observation.get("photo") or ""

    columns = [
        "species_id", "Engelse naam", "Wetenschappelijke naam",
        "Waarnemingen in gebied", "Familie", "Familie wetenschappelijk", "family_id",
        "Orde", "Orde wetenschappelijk", "order_id", "Foto", "iNaturalist",
    ]
    if not grouped:
        return pd.DataFrame(columns=columns), len(inside)
    frame = pd.DataFrame(grouped.values())
    return frame.sort_values(
        ["Waarnemingen in gebied", "Engelse naam"], ascending=[False, True]
    ).reset_index(drop=True), len(inside)


def build_fast_area_species(count_rows, group_label=""):
    """Build cards without extra API calls; skip leaves not resolved to species."""
    grouped = {}
    for item in count_rows:
        taxon = item.get("taxon") or {}
        rank = taxon.get("rank")
        ancestor_ids = taxon.get("ancestor_ids") or []
        if rank == "species" and taxon.get("id"):
            species_id = int(taxon["id"])
        elif rank in {"subspecies", "variety", "form"} and len(ancestor_ids) >= 2:
            species_id = int(ancestor_ids[-2])
        else:
            species_id = None
        if not species_id:
            continue
        row = grouped.setdefault(species_id, {
            "species_id": species_id,
            "Engelse naam": taxon.get("preferred_common_name") or taxon.get("name"),
            "Wetenschappelijke naam": taxon.get("name"),
            "Waarnemingen in gebied": 0,
            "Familie": "",
            "Familie wetenschappelijk": "",
            "family_id": None,
            "Orde": group_label,
            "Orde wetenschappelijk": group_label,
            "order_id": None,
            "Foto": taxon.get("photo") or "",
            "iNaturalist": f"https://www.inaturalist.org/taxa/{species_id}",
        })
        row["Waarnemingen in gebied"] += int(item.get("count") or 0)
    columns = [
        "species_id", "Engelse naam", "Wetenschappelijke naam",
        "Waarnemingen in gebied", "Familie", "Familie wetenschappelijk", "family_id",
        "Orde", "Orde wetenschappelijk", "order_id", "Foto", "iNaturalist",
    ]
    if not grouped:
        return pd.DataFrame(columns=columns), 0
    frame = pd.DataFrame(grouped.values())
    total_observations = int(frame["Waarnemingen in gebied"].sum())
    return frame.sort_values(
        ["Waarnemingen in gebied", "Engelse naam"], ascending=[False, True]
    ).reset_index(drop=True), total_observations


def enrich_area_taxonomy(frame_json):
    """Resolve the hierarchy only for species that pass the overview filter."""
    frame = pd.read_json(StringIO(frame_json), orient="split")
    lookup = fetch_leaf_taxonomy(tuple(sorted(int(x) for x in frame["species_id"].tolist())))
    return enrich_species_taxonomy(frame, lookup)


def fetch_personal_lifelist(username, iconic_taxa="", taxon_id=None, exclude_taxon_id=None):
    username = (username or "").strip()
    if not username:
        return {}, set(), 0

    def fetch_page(page):
        params = {
            "user_id": username,
            "per_page": 500,
            "page": page,
            "locale": "en",
        }
        if iconic_taxa:
            params["iconic_taxa"] = iconic_taxa
        if taxon_id:
            params["taxon_id"] = taxon_id
        if exclude_taxon_id:
            params["without_taxon_id"] = exclude_taxon_id
        return request_json(SPECIES_COUNTS_API, params)

    first = fetch_page(1)
    total = int(first.get("total_results", 0) or 0)
    page_count = max(1, math.ceil(total / 500))
    pages = {1: first.get("results", [])}
    if page_count > 1:
        with ThreadPoolExecutor(max_workers=min(8, page_count - 1)) as executor:
            futures = {executor.submit(fetch_page, page): page for page in range(2, page_count + 1)}
            for future in as_completed(futures):
                pages[futures[future]] = future.result().get("results", [])
    rows = [item for page in range(1, page_count + 1) for item in pages.get(page, [])]

    compact = [(compact_taxon(item.get("taxon")), int(item.get("count") or 0)) for item in rows]
    # Exact species need no extra taxonomy request. Only lower-rank leaf taxa
    # (subspecies, varieties, etc.) need their ancestry resolved back to species.
    lower_rank_leaf_ids = {
        int(taxon["id"])
        for taxon, _ in compact
        if taxon.get("rank") != "species" and taxon.get("id")
    }
    lookup = fetch_leaf_taxonomy(tuple(sorted(lower_rank_leaf_ids)))
    counts = {}
    lineage_ids = set()
    for taxon, count in compact:
        species_id = (
            int(taxon["id"])
            if taxon.get("rank") == "species" and taxon.get("id")
            else rank_id(taxon, lookup, "species")
        )
        if not species_id:
            continue
        counts[species_id] = counts.get(species_id, 0) + count
        # Only a record that can be traced to an actual species proves that
        # the observer has seen a species from its family. A family-only or
        # genus-only identification must not make the whole family "known".
        lineage_ids.update(int(tid) for tid in (taxon.get("ancestor_ids") or []))
    return counts, lineage_ids, len(rows)


def fetch_personal_area_species(username, geometry_json, taxon_id=None, exclude_taxon_id=None):
    """Own observation counts per species inside the drawn polygon, across all years."""
    polygon = shape(json.loads(geometry_json))
    west, south, east, north = polygon.bounds
    params = {"user_id": username, "geo": "true", "locale": "en"}
    if taxon_id:
        params["taxon_id"] = taxon_id
    if exclude_taxon_id:
        params["without_taxon_id"] = exclude_taxon_id
    observations, _, truncated = fetch_observation_tile(
        tuple(sorted(params.items())), (south, west, north, east)
    )
    if truncated:
        raise RuntimeError(
            "Er zijn te veel eigen waarnemingen in dit gebied om de fotoranden "
            "betrouwbaar te bepalen. Probeer een kleiner gebied."
        )
    inside = {}
    for observation in observations:
        coords = (observation.get("geojson") or {}).get("coordinates") or []
        if len(coords) < 2 or not polygon.covers(Point(coords[0], coords[1])):
            continue
        if observation.get("id") is not None:
            inside[observation["id"]] = observation
    lower_ranks = {
        int(taxon["id"])
        for observation in inside.values()
        if (taxon := observation.get("taxon") or {}).get("id")
        and taxon.get("rank") != "species"
    }
    lookup = fetch_leaf_taxonomy(tuple(sorted(lower_ranks))) if lower_ranks else {}
    species_counts = {}
    for observation in inside.values():
        taxon = observation.get("taxon") or {}
        species_id = (
            int(taxon["id"])
            if taxon.get("rank") == "species" and taxon.get("id")
            else rank_id(taxon, lookup, "species")
        )
        if species_id:
            species_counts[species_id] = species_counts.get(species_id, 0) + 1
    return species_counts


