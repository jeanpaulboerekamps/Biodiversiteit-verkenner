"""The explorer's resumable stages, independent of the UI."""
from base64 import b64encode, b64decode
from io import StringIO
import json

import pandas as pd
from shapely.geometry import shape

from background import canonical, fingerprint, stage_key, store
from calculations import (
    build_explore_params, fetch_area_species_counts, build_fast_area_species,
    fetch_personal_lifelist, fetch_personal_area_species, enrich_area_taxonomy,
)
from pdf_export import create_overview_pdf, _photo

PHOTO_CACHE_VERSION = "photo-v1"

def dataframe_from_json(value):
    # Avoid pandas interpreting numeric-looking species names as integers.
    return pd.read_json(StringIO(value), orient="split", convert_dates=False,
                        dtype={"Engelse naam": str, "Wetenschappelijke naam": str})

def mapping_from_json(value):
    return {int(k): int(v) for k, v in (value or {}).items()}

def make_spec(area, geometry, username, years, months, quality_label, quality_value,
              group_label, selected_taxon):
    params = build_explore_params(years, months, quality_value, group_label, selected_taxon)
    west, south, east, north = shape(geometry).bounds
    context = selected_taxon["label"] if selected_taxon else group_label
    return {
        "area": area, "geometry": geometry, "username": username.strip(),
        "years": list(years), "months": sorted(months), "quality_label": quality_label,
        "group_label": group_label, "selected_taxon": selected_taxon,
        "params": params, "bbox": [south, west, north, east],
        "context": "" if context == "Alle soortgroepen" else context,
    }

def stage_keys(run):
    s, gen = run["spec"], run["generation"]
    p = s["params"]
    filters = (p.get("taxon_id"), p.get("without_taxon_id"))
    result = {"area": stage_key(gen, "area", p, s["bbox"], s["context"])}
    if s["username"]:
        result.update(
            world=stage_key(gen, "world", s["username"], filters),
            local=stage_key(gen, "local", s["username"], s["geometry"], filters),
        )
    return result

def ensure_run(run):
    """Continue all missing stages even if the user closes the browser tab."""
    db = store()
    keys = stage_keys(run)
    states = {name: db.status(key)[0] for name, key in keys.items()}
    if states["area"] == "error" or all(state in ("done", "error") for state in states.values()):
        return
    s, gen = run["spec"], run["generation"]
    params = s["params"]
    taxon, exclude = params.get("taxon_id"), params.get("without_taxon_id")

    def area():
        rows, total, truncated = fetch_area_species_counts(
            tuple(sorted(params.items())), tuple(s["bbox"]))
        frame, observations = build_fast_area_species(rows, s["context"])
        return dict(frame=frame.to_json(orient="split"), api_total=total,
                    observation_total=observations, truncated=bool(truncated))

    def world():
        counts, lineage, total = fetch_personal_lifelist(s["username"], "", taxon, exclude)
        return dict(counts=counts, lineage=sorted(lineage), total=total)

    def local():
        return fetch_personal_area_species(s["username"], canonical(s["geometry"]), taxon, exclude)

    def pipeline():
        db.run_stage(keys["area"], area, gen)
        if db.status(keys["area"])[0] != "done":
            return
        if "world" in keys:
            db.run_stage(keys["world"], world, gen)
            db.run_stage(keys["local"], local, gen)

    db.submit("run:" + run["id"], pipeline)

def taxonomy_key(run, frame_json):
    return stage_key(run["generation"], "taxonomy", fingerprint(frame_json))

def ensure_taxonomy(run, frame_json):
    key = taxonomy_key(run, frame_json)
    store().submit_stage(key, lambda: enrich_area_taxonomy(frame_json).to_json(orient="split"),
                         run["generation"])
    return key

def cached_photo(url):
    if not url:
        return None
    db = store()
    key = fingerprint(PHOTO_CACHE_VERSION, url)
    with db.locked(key):
        cached = db.get(key)
        if cached is not None:
            return b64decode(cached)
        data = _photo(url)
        if data:
            db.put(key, b64encode(data).decode("ascii"))
        return data

def ensure_pdf(key, visible_json, meta, kwargs, gen):
    def generate():
        data, failed = create_overview_pdf(dataframe_from_json(visible_json), meta,
                                           photo_loader=cached_photo, **kwargs)
        return {"pdf": b64encode(data).decode("ascii"), "failed": failed}
    store().submit_stage(key, generate, gen)
