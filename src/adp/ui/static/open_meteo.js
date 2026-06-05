// Open-Meteo helpers for the DHMİ Live form.
// - "Open-Meteo'dan Çek" button  → populates visible weather fields
// - On submit                    → derives temporal + route hidden fields
// Weather fields stay editable so the user can run "what if the weather were X?" scenarios.

const WMO_TO_CATEGORY = {
    0: "clear", 1: "cloudy", 2: "cloudy", 3: "cloudy",
    45: "fog", 48: "fog",
    51: "rain", 53: "rain", 55: "rain", 61: "rain", 63: "rain", 65: "rain", 67: "rain",
    71: "snow", 73: "snow", 75: "snow", 77: "snow",
    80: "showers", 81: "showers", 82: "showers",
    85: "snow", 86: "snow",
    95: "thunderstorm", 96: "thunderstorm", 99: "thunderstorm",
};

function seasonOf(m) {
    if ([3, 4, 5].includes(m)) return 1;
    if ([6, 7, 8].includes(m)) return 2;
    if ([9, 10, 11].includes(m)) return 3;
    return 4;
}

function set(id, v) { document.getElementById(id).value = v; }

async function fetchAtHour(lat, lon, dateStr, hour) {
    const url = new URL("https://api.open-meteo.com/v1/forecast");
    url.searchParams.set("latitude", lat);
    url.searchParams.set("longitude", lon);
    url.searchParams.set("start_date", dateStr);
    url.searchParams.set("end_date", dateStr);
    url.searchParams.set("hourly", "temperature_2m,wind_speed_10m,wind_direction_10m,precipitation,cloud_cover,visibility,weather_code");
    url.searchParams.set("timezone", "UTC");
    const r = await fetch(url);
    if (!r.ok) throw new Error(`Open-Meteo ${r.status}`);
    const h = (await r.json()).hourly;
    return {
        temp: h.temperature_2m[hour],
        wind_speed: h.wind_speed_10m[hour],
        wind_dir: Math.round(h.wind_direction_10m[hour]),
        precip: h.precipitation[hour],
        cloud: Math.round(h.cloud_cover[hour]),
        visibility: Math.round(h.visibility[hour]),
        category: WMO_TO_CATEGORY[h.weather_code[hour]] || "cloudy",
    };
}

function applyWeather(side, w) {
    set(`${side}_temperature_c`, w.temp);
    set(`${side}_wind_speed_kmh`, w.wind_speed);
    set(`${side}_wind_direction`, w.wind_dir);
    set(`${side}_precipitation_mm`, w.precip);
    set(`${side}_cloud_cover_pct`, w.cloud);
    set(`${side}_visibility_m`, w.visibility);
    set(`${side}_weather_category`, w.category);
}

async function autoFillWeather() {
    const status = document.getElementById("weather-status");
    const originOpt = document.querySelector("#origin-hub").selectedOptions[0];
    const destOpt = document.querySelector("#dest-hub").selectedOptions[0];
    const dt = new Date(document.getElementById("scheduled").value);
    if (isNaN(dt)) {
        status.innerHTML = `<span class="text-danger">⚠ Önce geçerli bir tarih-saat seç.</span>`;
        return;
    }

    const originHasCoords = originOpt.dataset.lat && originOpt.dataset.lon;
    const destHasCoords = destOpt.dataset.lat && destOpt.dataset.lon;

    if (!originHasCoords && !destHasCoords) {
        status.innerHTML = `<span class="text-warning">⚠ Seçilen havalimanlarında koordinat yok — hava değerlerini elle gir.</span>`;
        return;
    }

    status.innerHTML = `<span class="text-muted">Open-Meteo'dan çekiliyor…</span>`;
    const dateStr = dt.toISOString().slice(0, 10);
    const hour = dt.getUTCHours();

    const notes = [];
    try {
        if (originHasCoords) {
            const ow = await fetchAtHour(originOpt.dataset.lat, originOpt.dataset.lon, dateStr, hour);
            applyWeather("origin", ow);
            notes.push(`<span class="text-success">✓ Kalkış ${ow.temp}°C / ${ow.category}</span>`);
        } else {
            notes.push(`<span class="text-warning">⚠ ${originOpt.value}: koordinat yok, kalkış değerlerini elle gir</span>`);
        }
        if (destHasCoords) {
            const dw = await fetchAtHour(destOpt.dataset.lat, destOpt.dataset.lon, dateStr, hour);
            applyWeather("dest", dw);
            notes.push(`<span class="text-success">✓ Varış ${dw.temp}°C / ${dw.category}</span>`);
        } else {
            notes.push(`<span class="text-warning">⚠ ${destOpt.value}: koordinat yok, varış değerlerini elle gir</span>`);
        }
        status.innerHTML = notes.join(" · ");
    } catch (e) {
        status.innerHTML = `<span class="text-danger">Hava verisi alınamadı: ${e.message}</span>`;
    }
}

function fillHiddenOnSubmit() {
    const originOpt = document.querySelector("#origin-hub").selectedOptions[0];
    const destOpt = document.querySelector("#dest-hub").selectedOptions[0];
    const dt = new Date(document.getElementById("scheduled").value);
    if (isNaN(dt)) return false;

    const month = dt.getUTCMonth() + 1;
    const dow = (dt.getUTCDay() + 6) % 7;
    const hour = dt.getUTCHours();

    set("f_origin_iata", originOpt.value);
    set("f_destination_iata", destOpt.value);
    set("f_route_key", `${originOpt.value}_${destOpt.value}`);
    set("f_departure_month", month);
    set("f_departure_day_of_week", dow);
    set("f_departure_hour", hour);
    set("f_departure_season", seasonOf(month));
    set("f_is_weekend", [5, 6].includes(dow) ? "true" : "false");
    set("f_is_night_flight", (hour >= 22 || hour < 6) ? "true" : "false");
    return true;
}

// Prevent origin == destination. When one select changes, disable the matching
// option in the other; if that would disable the current selection, nudge it to
// the nearest enabled option so the form never ends up with both equal.
function syncAirportExclusion(sourceId) {
    const origin = document.getElementById("origin-hub");
    const dest = document.getElementById("dest-hub");

    for (const opt of origin.options) opt.disabled = opt.value === dest.value;
    for (const opt of dest.options) opt.disabled = opt.value === origin.value;

    const reselect = (el) => {
        if (!el.selectedOptions[0] || el.selectedOptions[0].disabled) {
            const alt = Array.from(el.options).find(o => !o.disabled);
            if (alt) el.value = alt.value;
        }
    };
    // Only nudge the *other* side — never override the select the user just touched
    if (sourceId === "origin-hub") reselect(dest); else reselect(origin);
}

// Wire UI
const dt0 = new Date(Date.now() + 2 * 3600 * 1000);
document.getElementById("scheduled").value = dt0.toISOString().slice(0, 16);

document.getElementById("origin-hub").addEventListener("change", () => syncAirportExclusion("origin-hub"));
document.getElementById("dest-hub").addEventListener("change", () => syncAirportExclusion("dest-hub"));
syncAirportExclusion();  // initial pass so the default selection isn't collision-prone

document.getElementById("fetch-weather").addEventListener("click", autoFillWeather);
document.getElementById("live-form").addEventListener("submit", e => {
    const origin = document.getElementById("origin-hub").value;
    const dest = document.getElementById("dest-hub").value;
    if (origin === dest) {
        alert("Kalkış ve varış havalimanları farklı olmalı.");
        e.preventDefault();
        return;
    }
    if (!fillHiddenOnSubmit()) e.preventDefault();
});
