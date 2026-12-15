const find = (selector) => document.querySelector(selector);
const form = find('#filters');
const station = find('#station');
const canvas = find('#map');
const markers = find('#markers');
const limit = 20;
const number = new Intl.NumberFormat('ru');
const date = new Intl.DateTimeFormat('ru', {
  dateStyle: 'short', timeStyle: 'short', timeZone: 'Europe/Minsk',
});
const qualifiers = { lt: '<', le: '≤', gt: '>', ge: '≥' };

let filters = new URLSearchParams();
let stations = [];
let sources = new Map();
let border = [];
let offset = 0;
let stationRequest;
let measurementRequest;

async function get(path, signal) {
  const response = await fetch(path, { signal });
  if (!response.ok) throw new Error('HTTP ' + response.status);
  return response.json();
}

function api(resource, params = new URLSearchParams()) {
  return '/api/v1/' + resource + '?' + params;
}

function safeLink(label, rawUrl) {
  const link = document.createElement('span');
  link.textContent = label;
  if (!URL.canParse(rawUrl)) return link;
  const url = new URL(rawUrl);
  if (!['https:', 'http:'].includes(url.protocol)) return link;
  const anchor = document.createElement('a');
  anchor.textContent = label;
  anchor.href = url.href;
  return anchor;
}

async function loadCatalog() {
  const results = await Promise.allSettled([get(api('sources')), get(api('parameters'))]);
  const [sourceResult, parameterResult] = results;
  if (sourceResult.status === 'fulfilled') {
    for (const source of sourceResult.value) {
      sources.set(source.code, source.title);
      form.elements.source.add(new Option(source.title, source.code));
      const item = document.createElement('li');
      item.append(safeLink(source.title, source.url), ' · ' + number.format(source.stations) + ' станций');
      find('#source-list').append(item);
    }
    if (!sources.size) find('#source-list').textContent = 'Источников пока нет.';
  } else {
    find('#source-list').textContent = 'Не удалось загрузить источники.';
  }
  if (parameterResult.status === 'fulfilled') {
    for (const parameter of parameterResult.value) {
      form.elements.parameter.add(new Option(parameter.name, parameter.code));
    }
  }
  if (results.some(result => result.status === 'rejected')) {
    const status = find('#catalog-status');
    status.textContent = 'Часть справочников недоступна. Обновите страницу для повторной загрузки.';
    status.hidden = false;
  }
}

function drawMap() {
  const width = canvas.clientWidth;
  const height = canvas.clientHeight;
  if (!width || !height) return;
  const ratio = window.devicePixelRatio || 1;
  canvas.width = width * ratio;
  canvas.height = height * ratio;
  const ctx = canvas.getContext('2d');
  ctx.scale(ratio, ratio);

  const local = ([lon, lat]) => lon >= 22 && lon <= 34 && lat >= 50 && lat <= 57;
  const geographicPoints = stations.map(feature => feature.geometry.coordinates);
  const regional = !geographicPoints.length || geographicPoints.some(local);
  const coordinates = regional ? [[22, 50], [34, 57], ...geographicPoints] : geographicPoints;
  let west = 180, east = -180, south = 90, north = -90;
  for (const [lon, lat] of coordinates) {
    west = Math.min(west, lon);
    east = Math.max(east, lon);
    south = Math.min(south, lat);
    north = Math.max(north, lat);
  }
  const longitudeScale = Math.cos((south + north) * Math.PI / 360);
  const scale = Math.min((width - 36) / Math.max(0.1, (east - west) * longitudeScale),
    (height - 36) / Math.max(0.1, north - south));
  const project = ([lon, lat]) => [
    width / 2 + (lon - (west + east) / 2) * longitudeScale * scale,
    height / 2 - (lat - (south + north) / 2) * scale,
  ];

  if (regional) {
    ctx.beginPath();
    for (const ring of border) {
      ring.forEach((point, index) => {
        const [x, y] = project(point);
        if (!index) ctx.moveTo(x, y);
        else ctx.lineTo(x, y);
      });
      ctx.closePath();
    }
    ctx.fillStyle = '#c9d6c1';
    ctx.strokeStyle = '#58745f';
    ctx.fill('evenodd');
    ctx.stroke();
  }
  const points = document.createDocumentFragment();
  for (const { properties, geometry } of stations) {
    const [x, y] = project(geometry.coordinates);
    const marker = document.createElement('button');
    marker.type = 'button';
    marker.tabIndex = -1;
    marker.className = 'marker';
    marker.dataset.station = properties.id;
    marker.title = properties.name;
    marker.style.left = x + 'px';
    marker.style.top = y + 'px';
    points.append(marker);
  }
  markers.replaceChildren(points);
  showStation();
}

function showStation() {
  const active = stations.find(feature => String(feature.properties.id) === station.value);
  const link = find('#station-link');
  find('#station-title').textContent = active?.properties.name ?? 'Все станции';
  link.hidden = !active;
  if (active) {
    const [lon, lat] = active.geometry.coordinates;
    find('#station-info').textContent = [
      active.properties.address,
      lat.toFixed(4) + '°, ' + lon.toFixed(4) + '°',
      sources.get(active.properties.source) ?? active.properties.source,
    ].filter(Boolean).join(' · ');
    link.href = 'https://www.openstreetmap.org/?mlat=' + lat + '&mlon=' + lon + '#map=12/' + lat + '/' + lon;
  } else {
    find('#station-info').textContent = 'Выберите станцию на карте или в списке, чтобы посмотреть её измерения.';
  }
  for (const marker of markers.children) {
    marker.classList.toggle('active', marker.dataset.station === station.value);
  }
}

async function loadStations() {
  stationRequest?.abort();
  const request = new AbortController();
  stationRequest = request;
  const status = find('#map-status');
  status.textContent = 'Загрузка станций…';
  stations = [];
  station.options.length = 1;
  station.disabled = true;
  drawMap();
  try {
    const result = await get(api('stations/geojson', filters), request.signal);
    if (request.signal.aborted) return;
    stations = result.features;
    for (const { properties } of stations) {
      station.add(new Option(properties.name + ' · ' + properties.source, properties.id));
    }
    station.disabled = !stations.length;
    status.textContent = stations.length === 5000 ? 'Показано 5 000 станций. Уточните фильтры.'
      : stations.length ? 'Станций на карте: ' + number.format(stations.length) : 'Станции не найдены';
    drawMap();
  } catch (error) {
    if (!request.signal.aborted) status.textContent = 'Карта: ' + error.message + '. Примените фильтры повторно.';
  }
}

function renderRows(items) {
  const rows = document.createDocumentFragment();
  for (const item of items) {
    const row = document.createElement('tr');
    const value = (qualifiers[item.value_qualifier] ?? '') + String(item.value).replace('.', ',');
    const cells = [
      [item.station_name, item.sub_point_name].filter(Boolean).join(' · '),
      item.parameter_name,
      [value, item.unit].filter(Boolean).join(' '),
      date.format(new Date(item.measured_at)),
    ];
    for (const value of cells) row.insertCell().textContent = value;
    row.insertCell().append(safeLink(sources.get(item.source) ?? item.source, item.source_url));
    rows.append(row);
  }
  find('#rows').replaceChildren(rows);
}

async function loadMeasurements() {
  measurementRequest?.abort();
  const request = new AbortController();
  measurementRequest = request;
  const status = find('#measurement-status');
  const previous = find('#prev');
  const next = find('#next');
  const exportLink = find('#export');
  const query = new URLSearchParams(filters);
  if (station.value) query.set('station_id', station.value);
  const page = new URLSearchParams(query);
  page.set('limit', limit);
  page.set('offset', offset);
  status.textContent = 'Загрузка измерений…';
  previous.disabled = next.disabled = exportLink.hidden = true;
  renderRows([]);
  try {
    const result = await get(api('measurements', page), request.signal);
    if (request.signal.aborted) return;
    if (!result.items.length && offset > 0) {
      offset = Math.max(0, Math.floor((result.total - 1) / limit) * limit);
      return loadMeasurements();
    }
    renderRows(result.items);
    status.textContent = result.total
      ? number.format(offset + 1) + '–' + number.format(offset + result.items.length) + ' из ' + number.format(result.total)
      : 'Измерения по этим фильтрам не найдены.';
    previous.disabled = offset === 0;
    next.disabled = offset + limit >= result.total;
    query.set('delimiter', ';');
    query.set('bom', 'true');
    exportLink.href = api('measurements/export.csv', query);
    exportLink.hidden = result.total === 0;
  } catch (error) {
    if (!request.signal.aborted) status.textContent = 'Измерения: ' + error.message + '. Примените фильтры повторно.';
  }
}

function applyFilters() {
  filters = new URLSearchParams();
  for (const [name, value] of new FormData(form)) {
    if (value.trim()) filters.set(name, value.trim());
  }
  offset = 0;
  loadStations();
  loadMeasurements();
}

form.addEventListener('submit', event => {
  event.preventDefault();
  applyFilters();
});
form.addEventListener('reset', () => setTimeout(applyFilters, 0));
station.addEventListener('change', () => {
  showStation();
  offset = 0;
  loadMeasurements();
});
markers.addEventListener('click', event => {
  const marker = event.target.closest('.marker');
  if (!marker) return;
  station.value = marker.dataset.station;
  station.focus();
  station.dispatchEvent(new Event('change'));
});
find('#prev').addEventListener('click', () => {
  offset -= limit;
  loadMeasurements();
});
find('#next').addEventListener('click', () => {
  offset += limit;
  loadMeasurements();
});

new ResizeObserver(drawMap).observe(canvas);
get('/monitor/belarus.json').then(geometry => {
  border = geometry.type === 'Polygon' ? geometry.coordinates : geometry.coordinates.flat();
  drawMap();
}).catch(() => {
  const attribution = find('.map-footer a');
  attribution.removeAttribute('href');
  attribution.textContent = 'Граница на карте недоступна';
});
loadCatalog().then(applyFilters);
