from datetime import date
import base64
import html
import hashlib
import json
import logging
import re
import zlib

import folium
import pandas as pd
import streamlit as st
from folium.plugins import Draw
from shapely.geometry import shape
from streamlit_folium import st_folium
from pdf_export import species_border
from taxonomy import sort_species_overview
from calculations import MONTHS, SPECIES_GROUPS, search_orders_and_families
from background import store, stage_key
from jobs import (make_spec, stage_keys, ensure_run, ensure_taxonomy, ensure_pdf,
                  dataframe_from_json, mapping_from_json)

log = logging.getLogger("biodiversiteit-verkenner")


def checkpoint(message):
    log.info(message)


st.set_page_config(
    page_title="Biodiversiteit Verkenner",
    page_icon="🧭",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
<style>
.block-container {padding-top:1.3rem;padding-bottom:4rem;max-width:1220px}
div.stButton > button, div.stDownloadButton > button {
  min-height:50px;font-size:1.02rem;border-radius:12px;width:100%
}
.release-badge {display:inline-block;padding:.25rem .65rem;border-radius:999px;
  background:#e3f2fd;color:#0d4771;font-weight:700;margin-bottom:.55rem}
.intro {padding:1rem 1.15rem;border-radius:18px;margin:.2rem 0 1rem;
  border:1px solid rgba(30,136,229,.2);background:linear-gradient(135deg,#eef8ff,#f2fbf4)}
.active-area {padding:.7rem .9rem;border-radius:14px;background:rgba(33,150,243,.08);
  border-left:4px solid #2196f3;margin:.2rem 0 .7rem}
.species-grid {display:grid;grid-template-columns:repeat(auto-fill,minmax(220px,1fr));
  gap:1rem;margin:.75rem 0 1rem}
.species-card {min-width:0;border:1px solid rgba(49,63,72,.18);border-radius:14px;
  overflow:hidden;background:var(--secondary-background-color);box-shadow:0 2px 8px rgba(0,0,0,.08)}
.species-card.unseen {border:3px solid #e53935;box-shadow:0 2px 10px rgba(229,57,53,.24)}
.species-card.seen-here {border:3px solid #228b45;box-shadow:0 2px 10px rgba(34,139,69,.24)}
.species-card.only-here {border:3px solid #1976d2;box-shadow:0 2px 10px rgba(25,118,210,.24)}
.species-card a {color:inherit;text-decoration:none}
.species-photo {display:block;width:100%;height:178px;object-fit:cover;background:#e5e7e9}
.species-photo-empty {height:178px;display:flex;align-items:center;justify-content:center;
  background:linear-gradient(135deg,#dce9ef,#edf5e7);font-size:2.2rem}
.species-body {padding:.8rem .85rem .9rem}
.species-name {font-size:1.08rem;font-weight:750;line-height:1.15;margin-bottom:.18rem}
.species-scientific {font-size:.88rem;font-style:italic;opacity:.68;white-space:nowrap;
  overflow:hidden;text-overflow:ellipsis;margin-bottom:.62rem}
.species-stats {display:flex;gap:.45rem;flex-wrap:wrap;margin-bottom:.55rem}
.species-pill {font-size:.78rem;padding:.2rem .45rem;border-radius:999px;
  background:rgba(33,150,243,.12)}
[data-testid="stFileUploaderDropzone"] button {min-height:46px}
[data-testid="stCheckbox"] [data-baseweb="checkbox"] > div {border-radius:50% !important}
@media (max-width:768px){.block-container{padding-left:.8rem;padding-right:.8rem}}
@media (max-width:540px){.species-grid{grid-template-columns:repeat(2,minmax(0,1fr));gap:.65rem}
  .species-photo,.species-photo-empty{height:132px}.species-body{padding:.65rem}
  .species-name{font-size:.95rem}}
</style>
""",
    unsafe_allow_html=True,
)


def init_state():
    defaults = {
        "areas": {}, "active_area": None, "show_area_creator": False,
        "taxon_candidates": [], "selected_species_group": "Alle soortgroepen",
        "last_area_upload": None, "upload_generation": 0,
        "active_run_id": None, "resume_checked": False, "taxon_search_key": None,
        "selected_taxon_value": None, "active_view": {},
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def update_url(area_id, run_id=None):
    """One URL update per explicit action; do not touch the URL during polling."""
    params = st.query_params.to_dict()
    for key in ("gebied", "verkenning", "sortering", "minimum", "kaarten", "pdf"):
        params.pop(key, None)
    if area_id:
        params["gebied"] = area_id
    if run_id:
        params["verkenning"] = run_id
    if params != st.query_params.to_dict():
        st.query_params.from_dict(params)


def activate_area(name, geometry):
    st.session_state.areas[name] = geometry
    st.session_state.active_area = name
    st.session_state.active_area_choice = name
    st.session_state.active_run_id = None
    st.session_state.active_view = {}
    st.session_state.pop("missing_saved_run", None)
    area_id = store().save_area(name, geometry)
    update_url(area_id)


def restore_run():
    """Restore a saved search and its inputs before rendering any widgets."""
    if st.session_state.resume_checked:
        return
    st.session_state.resume_checked = True
    run_id = st.query_params.get("verkenning", "")
    if not run_id:
        return
    run = store().get_run(run_id)
    if not run:
        st.session_state["missing_saved_run"] = True
        return
    spec = run["spec"]
    st.session_state.active_run_id = run_id
    st.session_state.areas[spec["area"]] = spec["geometry"]
    st.session_state.active_area = spec["area"]
    st.session_state.explorer_username = spec["username"]
    st.session_state.explorer_years = tuple(spec["years"])
    st.session_state.explorer_quality = spec["quality_label"]
    st.session_state.selected_species_group = spec["group_label"]
    for month in MONTHS:
        st.session_state[f"month_{month}"] = month in spec["months"]
    for index, label in enumerate(SPECIES_GROUPS):
        st.session_state[f"species_group_{index}"] = label == spec["group_label"]
    if spec["selected_taxon"]:
        st.session_state.taxon_candidates = [spec["selected_taxon"]]
        st.session_state.selected_taxon_option = spec["selected_taxon"]
        st.session_state.selected_taxon_value = spec["selected_taxon"]
    st.session_state.active_area_choice = spec["area"]
    restore_view(run_id)


def restore_view(run_id):
    view = store().get_view(run_id)
    # Backwards compatibility with bookmarked 1.24 result URLs.
    for key in ("sortering", "minimum", "kaarten", "pdf"):
        if key not in view and key in st.query_params:
            view[key] = st.query_params[key]
            store().set_view(run_id, key, view[key])
    st.session_state.active_view = view
    st.session_state.species_overview_sort = (
        "Taxonomie (rijk → soort)" if view.get("sortering") == "tax" else "Aantal waarnemingen")
    for param, key, low, default in (
        ("minimum", "species_overview_minimum", 1, 1),
        ("kaarten", "limit_mijn_ervaring_per_soort", 10, 50),
    ):
        try:
            st.session_state[key] = max(low, int(view.get(param, default)))
        except (ValueError, TypeError):
            st.session_state[key] = default


def remember_view(param, value):
    view = st.session_state.active_view
    if view.get(param) != value:
        view[param] = value
        run_id = st.session_state.active_run_id
        if run_id:
            store().set_view(run_id, param, value)


def show_task_status(key, label, retry):
    state, detail = store().status(key)
    if state == "done":
        st.caption(f"✓ {label} · opgeslagen {pd.Timestamp(detail, unit='s', tz='UTC').tz_convert('Europe/Amsterdam'):%d-%m %H:%M}")
    elif state == "error":
        st.warning(f"{label} kon niet worden afgerond: {detail}")
        if st.button("Opnieuw proberen", key=retry):
            store().clear_error(key)
            st.caption("De taak wordt bij de volgende update hervat.")
    else:
        st.caption(("⏳ " if state == "running" else "◷ ") + label + (" wordt berekend…" if state == "running" else " staat in de wachtrij…"))
    return state


def select_species_group(selected_label):
    """Keep the checkbox grid single-choice while retaining the month styling."""
    st.session_state.selected_species_group = selected_label
    for index, label in enumerate(SPECIES_GROUPS):
        st.session_state[f"species_group_{index}"] = label == selected_label
    st.session_state.taxon_candidates = []
    st.session_state.taxon_search_key = None
    st.session_state.selected_taxon_value = None
    st.session_state.pop("selected_taxon_option", None)


def normalize_geometry_longitudes(geometry):
    """Map wrapped Leaflet longitudes back to the standard -180..180 range."""
    if not isinstance(geometry, dict):
        return geometry

    def normalize_coordinates(value):
        if (
            isinstance(value, list)
            and len(value) >= 2
            and isinstance(value[0], (int, float))
            and isinstance(value[1], (int, float))
        ):
            longitude = float(value[0])
            if not -180.0 <= longitude < 180.0:
                longitude = ((longitude + 180.0) % 360.0) - 180.0
            return [longitude, *value[1:]]
        if isinstance(value, list):
            return [normalize_coordinates(item) for item in value]
        return value

    normalized = dict(geometry)
    if "coordinates" in normalized:
        normalized["coordinates"] = normalize_coordinates(normalized["coordinates"])
    if "geometries" in normalized:
        normalized["geometries"] = [
            normalize_geometry_longitudes(item) for item in normalized["geometries"]
        ]
    return normalized


def restore_remembered_area():
    if st.session_state.areas:
        return
    token = st.query_params.get("gebied")
    if not token:
        return
    try:
        payload = store().get_area(token)
        if payload is None:
            # 1.23/1.24 links encoded compressed GeoJSON directly.
            padded = token + "=" * (-len(token) % 4)
            payload = json.loads(zlib.decompress(base64.urlsafe_b64decode(padded)).decode("utf-8"))
        name = str(payload["name"])
        geometry = normalize_geometry_longitudes(payload["geometry"])
        restored = shape(geometry)
        if restored.is_empty or not restored.is_valid:
            return
        st.session_state.areas[name] = geometry
        st.session_state.active_area = name
        st.session_state.active_area_choice = name
    except Exception:
        pass


def area_geojson(name, geometry):
    geometry = normalize_geometry_longitudes(geometry)
    return json.dumps(
        {
            "type": "FeatureCollection",
            "features": [{
                "type": "Feature",
                "properties": {"name": name},
                "geometry": geometry,
            }],
        },
        ensure_ascii=False,
        indent=2,
    )


def area_filename(name):
    safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in name).strip("_")
    return f"{safe or 'te_verkennen_gebied'}.geojson"


def show_species_grid(frame, include_personal=False, highlight_unseen=False,
                      seen_here=None, key="species", pdf_meta=None,
                      pdf_sort="Aantal waarnemingen", pdf_minimum=1,
                      pdf_username="", personal_ready=False, grouped=False, pdf_available=True):
    # Reserve the top position while reading the slider before building exports.
    export_controls = st.container()
    maximum = len(frame)
    limit_key = f"limit_{key}"
    if maximum > 10:
        st.session_state[limit_key] = min(maximum, max(10, st.session_state.get(limit_key, 50)))
        shown = st.slider("Aantal soorten tonen", 10, maximum, key=limit_key)
        remember_view("kaarten", shown)
    else:
        shown = maximum
    visible = frame.head(shown)
    columns = ["Engelse naam", "Wetenschappelijke naam", "Waarnemingen in gebied"]
    if include_personal:
        columns.append("Mijn waarnemingen wereldwijd")
    columns += ["Familie", "Orde"]
    if grouped:
        columns += ["Subfamilie", "Tribus", "Subtribus", "Geslacht"]
    with export_controls:
        csv_col, pdf_col = st.columns(2)
        with csv_col:
            st.download_button(
                "⬇️ Tabel downloaden als CSV",
                frame[columns].to_csv(index=False).encode("utf-8-sig"),
                file_name=f"{key}.csv", mime="text/csv", key=f"csv_{key}", on_click="ignore",
            )
        if pdf_meta is not None and not pdf_available:
            with pdf_col:
                st.caption("PDF beschikbaar zodra de gekozen vergelijking en sortering klaar zijn.")
        if pdf_meta is not None and pdf_available:
            safe_area = re.sub(r"[^a-zA-Z0-9_-]+", "-", pdf_meta.get("area") or "gebied").strip("-") or "gebied"
            fingerprint = hashlib.sha256((visible.to_json(orient="split") + json.dumps(
                [pdf_meta, pdf_sort, pdf_minimum, pdf_username, personal_ready,
                 include_personal, highlight_unseen, seen_here or {}], sort_keys=True,
            )).encode()).hexdigest()
            pdf_key = stage_key("shared", "pdf", fingerprint)
            visible_json = visible.to_json(orient="split")
            kwargs = dict(
                sort_by=pdf_sort, minimum=pdf_minimum,
                username=pdf_username, personal_ready=personal_ready,
                seen_here=seen_here, include_personal=include_personal,
                highlight_unseen=highlight_unseen,
                summary={
                    "species": len(frame),
                    "observations": int(frame["Waarnemingen in gebied"].sum()),
                    "unseen": int((frame["Mijn waarnemingen wereldwijd"] == 0).sum()) if include_personal else 0,
                },
            )
            requested = st.session_state.active_view.get("pdf") == pdf_key
            with pdf_col:
                state, _ = store().status(pdf_key)
                if state == "done":
                    cached = store().get(pdf_key)
                    st.download_button(
                        "⬇️ Fotokaarten als PDF downloaden", base64.b64decode(cached["pdf"]),
                        file_name=f"biodiversiteit-{safe_area}.pdf", mime="application/pdf",
                        key=f"pdf_{key}", on_click="ignore",
                    )
                    if cached["failed"]:
                        st.warning(f"{cached['failed']} foto(s) konden niet worden geladen.")
                        if st.button("Foto’s opnieuw proberen", key=f"retry_pdf_{key}"):
                            store().invalidate(pdf_key)
                            remember_view("pdf", pdf_key)
                            ensure_pdf(pdf_key, visible_json, pdf_meta, kwargs, "shared")
                else:
                    if not requested and st.button("📄 Fotokaarten als PDF maken", key=f"prepare_pdf_{key}"):
                        remember_view("pdf", pdf_key)
                        requested = True
                    if requested:
                        ensure_pdf(pdf_key, visible_json, pdf_meta, kwargs, "shared")
                        show_task_status(pdf_key, f"PDF met {shown} fotokaarten", f"retry_pdf_error_{key}")
        st.caption(f"PDF: de {shown} zichtbare fotokaarten, met dezelfde volgorde en gekleurde randen. CSV: alle {maximum} gefilterde soorten.")
    if frame.empty:
        st.info("Binnen deze filters zijn geen soorten gevonden.")
        return
    def render_cards(rows):
        cards = []
        for _, row in rows.iterrows():
            name = html.escape(str(row.get("Engelse naam") or row.get("Wetenschappelijke naam") or "Unknown species"))
            scientific = html.escape(str(row.get("Wetenschappelijke naam") or ""))
            photo_url = html.escape(str(row.get("Foto") or ""), quote=True)
            taxon_url = html.escape(str(row.get("iNaturalist") or "#"), quote=True)
            observations = int(row.get("Waarnemingen in gebied") or 0)
            personal = int(row.get("Mijn waarnemingen wereldwijd") or 0)
            border_class, _ = species_border(row, seen_here, highlight_unseen)
            card_class = "species-card" + (f" {border_class}" if border_class else "")
            photo = (
                f'<img class="species-photo" src="{photo_url}" alt="{name}" loading="lazy">'
                if photo_url else '<div class="species-photo-empty">🌿</div>'
            )
            personal_pill = (
                f'<span class="species-pill">Mijn totaal: {personal:,}</span>'
                if include_personal else ""
            )
            cards.append(
                f'<article class="{card_class}">'
                f'<a href="{taxon_url}" target="_blank" rel="noopener">{photo}'
                '<div class="species-body">'
                f'<div class="species-name">{name}</div>'
                f'<div class="species-scientific">{scientific}</div>'
                '<div class="species-stats">'
                f'<span class="species-pill">{observations:,} in gebied</span>{personal_pill}'
                '</div>'
                '</div></a></article>'
            )
        st.markdown('<div class="species-grid">' + "".join(cards) + '</div>', unsafe_allow_html=True)

    if not grouped:
        render_cards(visible)
    else:
        # Group on scientific names, so translations do not split taxa.
        hierarchy = ["Rijk", "Stam", "Klasse", "Orde", "Familie", "Subfamilie", "Tribus", "Subtribus"]
        previous = None
        for genus, group in visible.groupby(
            [f"{rank} wetenschappelijk" for rank in hierarchy] + ["Geslacht wetenschappelijk"],
            sort=False, dropna=False,
        ):
            lineage = genus[:-1]
            for level, (rank, value) in enumerate(zip(hierarchy, lineage)):
                if previous is None or value != previous[level] or lineage[:level] != previous[:level]:
                    if rank in ("Familie", "Subfamilie", "Tribus", "Subtribus"):
                        st.markdown(f"{'####' if rank == 'Familie' else '#####'} {rank}: {html.escape(str(value))}")
                    elif rank == "Orde":
                        st.markdown(f"#### {rank}: {html.escape(str(value))}")
            previous = lineage
            genus_name = genus[-1]
            genus_name = str(genus_name) if pd.notna(genus_name) else "Onbekend"
            with st.expander(f"{genus_name} — {len(group)} soorten", expanded=True):
                render_cards(group)


init_state()
restore_run()
restore_remembered_area()

st.markdown('<span class="release-badge">Versie 1.25 · stabiel verkennen</span>', unsafe_allow_html=True)
st.title("🧭 Biodiversiteit Verkenner")
st.markdown(
    '<div class="intro"><b>Ontdek natuurgebieden waar je nog niet bent geweest.</b><br>'
    'Kies of teken een gebied en bekijk welke soorten daar vaak worden waargenomen, '
    'welke voor jou nieuw zijn en waar zelfs een nieuwe familie op je kan wachten.</div>',
    unsafe_allow_html=True,
)

def reset_area_picker():
    st.session_state.upload_generation += 1
    st.session_state.last_area_upload = None


pick_col, new_col = st.columns([3, 1])
with pick_col:
    uploaded = st.file_uploader(
        "Selecteer een bewaard gebied",
        type=["geojson", "json"],
        key=f"explorer_area_upload_{st.session_state.upload_generation}",
    )
    st.button("Gebied opnieuw kiezen", key="reset_area_picker", on_click=reset_area_picker,
              help="Maakt de bestandskiezer leeg, zonder je actieve gebied of bewaarde verkenning te wissen.")
with new_col:
    st.write("")
    if st.button("➕ Nieuw gebied maken", key="toggle_area_creator"):
        st.session_state.show_area_creator = not st.session_state.show_area_creator

if uploaded is None:
    st.session_state.last_area_upload = None
else:
    raw = uploaded.getvalue()
    upload_key = hashlib.sha256(raw).hexdigest()
    if st.session_state.last_area_upload != upload_key:
        # Remember the processed bytes, even if they are invalid, to avoid
        # repeatedly importing the same file or resetting the active area.
        st.session_state.last_area_upload = upload_key
        try:
            payload = json.loads(raw.decode("utf-8-sig"))
            features = (
                payload.get("features") or []
                if payload.get("type") == "FeatureCollection"
                else [payload] if payload.get("type") == "Feature" else []
            )
            if payload.get("type") in ("Polygon", "MultiPolygon"):
                features = [{"geometry": payload, "properties": {"name": uploaded.name.rsplit(".", 1)[0]}}]
            imported = []
            for number, feature in enumerate(features, 1):
                geometry = normalize_geometry_longitudes(feature.get("geometry"))
                if not geometry:
                    continue
                polygon = shape(geometry)
                if polygon.is_empty or not polygon.is_valid or polygon.geom_type not in ("Polygon", "MultiPolygon"):
                    continue
                name = str((feature.get("properties") or {}).get("name") or f"Gebied {number}").strip() or f"Gebied {number}"
                st.session_state.areas[name] = geometry
                imported.append(name)
            if not imported:
                st.warning("In dit bestand is geen bruikbaar gebied gevonden.")
            else:
                activate_area(imported[0], st.session_state.areas[imported[0]])
                st.success(f"Gebied geladen: {imported[0]}")
        except Exception as exc:
            st.error(f"Dit GeoJSON-bestand kon niet worden geopend: {exc}")

if st.session_state.show_area_creator:
    with st.container(border=True):
        st.subheader("Nieuw gebied maken")
        area_name = st.text_input("Naam van het gebied", placeholder="Bijvoorbeeld: De Biesbosch")
        center, zoom = [52.1, 5.3], 8
        if st.session_state.active_area in st.session_state.areas:
            current_geometry = shape(st.session_state.areas[st.session_state.active_area])
            center = [current_geometry.centroid.y, current_geometry.centroid.x]
            zoom = 13
        map_object = folium.Map(location=center, zoom_start=zoom, tiles="OpenStreetMap", control_scale=True)
        Draw(
            export=False,
            position="topleft",
            draw_options={
                "polyline": False, "circle": False, "circlemarker": False, "marker": False,
                "polygon": {"allowIntersection": False, "showArea": True}, "rectangle": True,
            },
            edit_options={"edit": True, "remove": True},
        ).add_to(map_object)
        map_state = st_folium(
            map_object, height=520, use_container_width=True,
            key="explorer_draw_map", returned_objects=["all_drawings"],
        )
        drawings = map_state.get("all_drawings") or []
        geometry = (
            normalize_geometry_longitudes(drawings[-1].get("geometry"))
            if drawings else None
        )
        clean_name = area_name.strip()
        ready = bool(clean_name and geometry)
        use_col, save_col = st.columns(2)
        with use_col:
            use_area = st.button("✅ Gebied gebruiken", type="primary", key="use_drawn_area")
        with save_col:
            st.download_button(
                "💾 Gebied op schijf bewaren",
                area_geojson(clean_name, geometry) if ready else "",
                area_filename(clean_name),
                "application/geo+json",
                disabled=not ready,
            )
        if use_area:
            if not clean_name:
                st.error("Geef het gebied eerst een naam.")
            elif not geometry:
                st.error("Teken eerst een gebied op de kaart.")
            else:
                activate_area(clean_name, geometry)
                st.session_state.show_area_creator = False
                st.rerun()

if st.session_state.areas:
    names = list(st.session_state.areas)
    current = st.session_state.active_area if st.session_state.active_area in names else names[0]
    if len(names) > 1:
        if st.session_state.get("active_area_choice") not in names:
            st.session_state.active_area_choice = current
        selected_area = st.selectbox("Actief gebied", names, key="active_area_choice")
        if selected_area != current:
            # The selectbox key cannot be changed after it was instantiated.
            st.session_state.active_area = selected_area
            st.session_state.active_run_id = None
            st.session_state.active_view = {}
            update_url(store().save_area(selected_area, st.session_state.areas[selected_area]))
    else:
        st.session_state.active_area = current
    st.markdown(
        f'<div class="active-area"><b>Actief gebied:</b> {html.escape(st.session_state.active_area)}</div>',
        unsafe_allow_html=True,
    )
    st.download_button(
        "💾 Actief gebied op schijf bewaren",
        area_geojson(st.session_state.active_area, st.session_state.areas[st.session_state.active_area]),
        area_filename(st.session_state.active_area),
        "application/geo+json", on_click="ignore",
    )

st.divider()
st.subheader("Zoekperiode en persoonlijke vergelijking")
current_year = date.today().year
username_col, years_col = st.columns([1, 1])
if "explorer_username" not in st.session_state:
    st.session_state.explorer_username = "jeanpaulboerekamps"
with username_col:
    username = st.text_input(
        "Openbare iNaturalist-gebruikersnaam",
        key="explorer_username",
        help="Nodig voor soorten die je nog nooit hebt gezien en nieuwe families. Geen wachtwoord nodig.",
    ).strip()
with years_col:
    year_range = st.slider("Jaren", 2008, current_year,
                           (max(2008, current_year - 9), current_year), key="explorer_years")

st.markdown("**Maanden van het jaar**")
month_columns = st.columns(4)
selected_months = []
for month, label in MONTHS.items():
    with month_columns[(month - 1) % 4]:
        if st.checkbox(label.capitalize(), key=f"month_{month}"):
            selected_months.append(month)
if not selected_months:
    st.caption("Kies minimaal één maand om het gebied te kunnen verkennen.")
quality_label = st.selectbox(
    "Kwaliteit van de waarnemingen",
    ["Research Grade en Needs ID", "Alle kwaliteitsniveaus", "Alleen Research Grade"],
    key="explorer_quality",
)
quality_value = {
    "Research Grade en Needs ID": "research,needs_id",
    "Alle kwaliteitsniveaus": "",
    "Alleen Research Grade": "research",
}[quality_label]

st.markdown("**Soortgroep vóór het verkennen**")
group_label = st.session_state.selected_species_group
if group_label not in SPECIES_GROUPS:
    group_label = "Alle soortgroepen"
    st.session_state.selected_species_group = group_label
group_columns = st.columns(4)
for index, label in enumerate(SPECIES_GROUPS):
    key = f"species_group_{index}"
    if key not in st.session_state:
        st.session_state[key] = label == group_label
    with group_columns[index % 4]:
        st.checkbox(label, key=key, on_change=select_species_group, args=(label,))
group_label = st.session_state.selected_species_group

st.markdown("**Eventueel één specifieke orde of familie kiezen**")
st.caption(
    "Zoek op een Nederlandse, Engelse of wetenschappelijke naam. Een gekozen "
    "orde of familie vervangt de hoofdgroep hierboven."
)
with st.form("taxon_search_form", clear_on_submit=False):
    taxon_search_col, taxon_button_col = st.columns([3, 1])
    with taxon_search_col:
        taxon_query = st.text_input(
            "Orde of familie",
            placeholder="Bijvoorbeeld: Lepidoptera, vlinders of Cyprinidae",
            label_visibility="collapsed",
        )
    with taxon_button_col:
        search_taxon = st.form_submit_button("Zoeken", use_container_width=True)
if search_taxon:
    st.session_state.pop("selected_taxon_option", None)
    st.session_state.selected_taxon_value = None
    st.session_state.taxon_candidates = []
    st.session_state.taxon_search_key = None
    query = taxon_query.strip()
    if len(query) < 2:
        st.warning("Typ minimaal twee tekens om te zoeken.")
    else:
        lookup_key = stage_key("shared", "taxon-search", query.casefold())
        st.session_state.taxon_search_key = lookup_key
        st.session_state.taxon_search_query = query
        store().submit_stage(lookup_key, lambda: search_orders_and_families(query), "shared")


@st.fragment(run_every=4 if st.session_state.taxon_search_key and store().status(st.session_state.taxon_search_key)[0] in ("waiting", "running") else None)
def render_taxon_search():
    lookup_key = st.session_state.taxon_search_key
    if lookup_key:
        state, detail = store().status(lookup_key)
        if state == "error":
            st.warning(f"Zoeken naar ordes en families is mislukt: {detail}")
            if st.button("Zoekopdracht opnieuw proberen", key="retry_taxon_search"):
                store().clear_error(lookup_key)
                query = st.session_state.taxon_search_query
                store().submit_stage(lookup_key, lambda: search_orders_and_families(query), "shared")
                st.rerun()
        elif state != "done":
            st.caption("⏳ Ordes en families zoeken op de achtergrond…")
        else:
            st.session_state.taxon_candidates = store().get(lookup_key) or []
            if not st.session_state.taxon_candidates:
                st.warning("Geen orde of familie gevonden. Probeer een andere naam.")
    if st.session_state.taxon_candidates:
        st.success(f"{len(st.session_state.taxon_candidates)} zoekresulta(a)t(en) gevonden.")
        candidate_options = [None] + st.session_state.taxon_candidates
        selected = st.selectbox(
            "Welke orde of familie wil je gebruiken?",
            candidate_options, key="selected_taxon_option",
            format_func=lambda item: (
                "Geen – gebruik alleen de hoofdgroep"
                if item is None
                else f"{item['label']} · {item['rank']}"
            ),
        )
        if selected != st.session_state.selected_taxon_value:
            st.session_state.selected_taxon_value = selected
            # Recompute the outer search filters only on an explicit selection.
            st.rerun()


render_taxon_search()
selected_taxon = st.session_state.selected_taxon_value

active_area = st.session_state.active_area
can_explore = bool(active_area and active_area in st.session_state.areas and selected_months)
current_spec = None
if can_explore:
    geometry = normalize_geometry_longitudes(st.session_state.areas[active_area])
    try:
        if shape(geometry).is_empty or not shape(geometry).is_valid:
            raise ValueError("Het gebied heeft geen geldige grens.")
        current_spec = make_spec(active_area, geometry, username, year_range, selected_months,
                                 quality_label, quality_value, group_label, selected_taxon)
    except Exception as exc:
        st.error(f"Gebied ongeldig: {exc}")
run = store().get_run(st.session_state.active_run_id) if st.session_state.active_run_id else None
same_search = bool(run and current_spec == run["spec"])
busy = bool(same_search and any(store().status(k)[0] in ("waiting", "running")
                                for k in stage_keys(run).values())
            and store().status(stage_keys(run)["area"])[0] != "error")
go_col, refresh_col = st.columns(2)
with go_col:
    start = st.button("🔎 Gebied verkennen", type="primary", disabled=current_spec is None)
with refresh_col:
    refresh = st.button("↻ Actuele gegevens ophalen", disabled=current_spec is None,
                        help="Start een nieuwe berekening met actuele iNaturalist-gegevens. Eerdere resultaten blijven bewaard.")
if refresh and busy:
    st.info("Deze verkenning wordt nog berekend. Laat de huidige taak eerst afronden.")
    refresh = False
if start or refresh:
    run = store().find_or_create_run(current_spec, refresh=refresh)
    st.session_state.active_run_id = run["id"]
    restore_view(run["id"])
    update_url(store().save_area(current_spec["area"], current_spec["geometry"]), run["id"])
    st.session_state.pop("missing_saved_run", None)
    same_search = True
    ensure_run(run)

if st.session_state.get("missing_saved_run"):
    st.warning("De vorige verkenning is niet meer op de server opgeslagen. Kies de zoekinstellingen en klik opnieuw op Gebied verkennen.")

# Auto-refresh only this result section. Never rerun the file picker or
# search form when a background stage changes state.
auto_update = st.checkbox("Resultaten automatisch bijwerken", value=True, key="auto_update",
                          help="Zet dit eventueel uit als je rustig wilt bladeren. Berekeningen blijven doorgaan.")
@st.fragment(run_every=5 if run and auto_update else None)
def render_results():
    frame = None
    run = store().get_run(st.session_state.active_run_id) if st.session_state.active_run_id else None
    if run:
        st.button("Resultaten bijwerken", key="manual_results_refresh",
                  help="Laadt de reeds berekende resultaten; start geen nieuwe berekening.")
        ensure_run(run)
        spec = run["spec"]
        keys = stage_keys(run)
        with st.container(border=True):
            st.markdown(f"**Verkenning: {spec['area']} · {spec['context'] or 'Alle soortgroepen'}**")
            month_text = ", ".join(MONTHS[m] for m in spec["months"])
            st.caption(f"{spec['years'][0]}–{spec['years'][1]} · {month_text} · {spec['quality_label']}"
                       + (f" · {spec['username']}" if spec["username"] else ""))
            st.caption("Berekeningen lopen op de server door terwijl je verder werkt. Bewaar deze pagina-URL om later op exact dezelfde verkenning terug te komen.")
            if not same_search:
                st.info("De invoer is gewijzigd. Onderstaande resultaten horen nog bij de bewaarde zoekopdracht. Klik op Gebied verkennen om de nieuwe selectie te starten.")
            area_state = show_task_status(keys["area"], "Soorten en aantallen in het gebied", "retry_area")
            if area_state == "done":
                if "world" in keys:
                    show_task_status(keys["world"], "Persoonlijke soortenlijst wereldwijd", "retry_world")
                    show_task_status(keys["local"], "Eigen vondsten binnen de gebiedsgrens", "retry_local")
            elif area_state != "error":
                st.caption("De persoonlijke vergelijking start automatisch na de gebiedsberekening.")
        if area_state == "done":
            data = store().get(keys["area"])
            frame = dataframe_from_json(data["frame"])
            meta = {k: spec[k] for k in ("area", "username", "years", "months", "quality_label", "group_label", "selected_taxon")}
            meta.update({k: data[k] for k in ("api_total", "observation_total", "truncated")})
            meta["taxon_id"] = spec["params"].get("taxon_id")
            meta["exclude_taxon_id"] = spec["params"].get("without_taxon_id")
            result_username = spec["username"]

    if frame is not None:
        st.divider()
        filtered = frame.copy()
        if meta.get("truncated"):
            st.warning(
                "De veiligheidsgrens voor een zeer soortenrijk gebied is bereikt. De meest "
                "waargenomen soorten staan erin, maar zeldzamere soorten kunnen ontbreken."
            )
        st.caption(
            f"Gebaseerd op {meta.get('observation_total', 0):,} waarnemingen binnen de "
            "kleinste rechthoek om het gekozen gebied in "
            f"{meta.get('years', ('?', '?'))[0]}–{meta.get('years', ('?', '?'))[1]}. "
            "Historische waarnemingen geven een kansbeeld, geen garantie dat een soort aanwezig is."
        )
        chosen_group = meta.get("selected_taxon", {}).get("label") if meta.get("selected_taxon") else meta.get("group_label")
        if chosen_group and chosen_group != "Alle soortgroepen":
            st.info(f"Vooraf geselecteerde soortgroep: **{chosen_group}**")

        st.subheader("Gebiedssoorten met mijn totale aantal waarnemingen")
        sort_col, minimum_col = st.columns(2)
        with sort_col:
            sort_by = st.selectbox(
                "Sorteer soorten op",
                ["Aantal waarnemingen", "Taxonomie (rijk → soort)"],
                key="species_overview_sort",
                help="Taxonomie groepeert op rijk, stam, klasse, orde, familie, subfamilie, tribus, subtribus en geslacht; "
                     "binnen elke groep alfabetisch op de wetenschappelijke naam.",
            )
        with minimum_col:
            minimum_observations = st.number_input(
                "Minimumaantal waarnemingen in gebied",
                min_value=1, value=1, step=1,
                key="species_overview_minimum",
                help="Toon alleen soorten met minstens dit aantal waarnemingen binnen "
                     "de gekozen jaren, maanden en overige zoekfilters. Geldt ook voor de downloads.",
            )
        filtered = filtered[
            filtered["Waarnemingen in gebied"] >= minimum_observations
        ].copy()
        st.caption(f"{len(filtered):,} van {len(frame):,} soorten voldoen aan het minimumaantal.")

        # Personal comparison is attached only when its matching stage is complete.
        # Until then neither red borders nor a misleading zero total are shown.
        personal_ready = "world" in keys and store().status(keys["world"])[0] == "done"
        personal_counts = mapping_from_json(store().get(keys["world"])["counts"]) if personal_ready else {}
        filtered["Mijn waarnemingen wereldwijd"] = (
            filtered["species_id"].map(personal_counts).fillna(0).astype(int)
        )
        unseen = filtered[~filtered["species_id"].isin(personal_counts)].copy()
        local_ready = "local" in keys and store().status(keys["local"])[0] == "done"
        seen_here = mapping_from_json(store().get(keys["local"])) if personal_ready and local_ready else {}

        metric_a, metric_b, metric_c = st.columns(3)
        metric_a.metric("Soorten in gebied", len(filtered))
        metric_b.metric("Waarnemingen", int(filtered["Waarnemingen in gebied"].sum()))
        metric_c.metric("Nog nooit gezien", len(unseen) if personal_ready else "—")
        if not result_username:
            st.info("Vul bovenaan je iNaturalist-gebruikersnaam in en start de verkenning.")
        elif not personal_ready:
            st.caption("Persoonlijke aantallen en rode randen verschijnen zodra de wereldwijde soortenlijst klaar is.")
        else:
            if not local_ready:
                st.caption("Blauwe en groene randen volgen na de gebiedscontrole.")
            st.caption(
                "Een rode kaartrand betekent dat je de soort nog nooit hebt waargenomen. "
                "Een blauwe kaartrand betekent dat je de soort uitsluitend binnen "
                "de getekende grens hebt waargenomen. Groen betekent dat je haar binnen "
                "én buiten het gebied hebt gezien, ongeacht jaar of maand."
            )
        remember_view("sortering", "tax" if sort_by != "Aantal waarnemingen" else "aantal")
        remember_view("minimum", minimum_observations)
        effective_sort = "Aantal waarnemingen"
        taxonomy_pending = False
        if sort_by != "Aantal waarnemingen" and not filtered.empty:
            # Keep taxonomic enrichment independent of personal counts and local borders.
            taxonomy_json = filtered.drop(columns=["Mijn waarnemingen wereldwijd"]).to_json(orient="split")
            tax_key = ensure_taxonomy(run, taxonomy_json)
            tax_state = show_task_status(tax_key, "Taxonomie voor de gefilterde soorten", "retry_taxonomy")
            if tax_state == "done":
                filtered = dataframe_from_json(store().get(tax_key))
                filtered["Mijn waarnemingen wereldwijd"] = filtered["species_id"].map(personal_counts).fillna(0).astype(int)
                effective_sort = sort_by
            else:
                taxonomy_pending = tax_state in ("waiting", "running")
                st.info("In de tussentijd zie je de soorten op aantal waarnemingen.")
        filtered = sort_species_overview(filtered, effective_sort)
        show_species_grid(
            filtered,
            include_personal=personal_ready,
            highlight_unseen=personal_ready,
            seen_here=seen_here,
            key="mijn_ervaring_per_soort",
            pdf_meta=meta,
            pdf_sort=effective_sort,
            pdf_minimum=minimum_observations,
            pdf_username=result_username,
            personal_ready=personal_ready,
            grouped=(effective_sort != "Aantal waarnemingen"),
            pdf_available=not taxonomy_pending and all(store().status(k)[0] in ("done", "error") for k in keys.values()),
        )



render_results()

st.divider()
st.caption(
    "Biodiversiteit Verkenner 1.25 · openbare gegevens van iNaturalist · "
    "je gebruikersnaam wordt alleen gebruikt om openbare waarnemingen te vergelijken."
)
