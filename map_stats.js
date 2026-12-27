// NightLight 공개 통계. 탭을 떠나면 예약을 취소하고 늦게 도착한 응답은 무시한다.
function createMapPanel(root, count, escape) {
  const fmt = new Intl.DateTimeFormat("sv-SE", {
    timeZone: "Asia/Seoul", year: "numeric", month: "2-digit", day: "2-digit",
    hour: "2-digit", minute: "2-digit", second: "2-digit"
  });
  const date = iso => fmt.format(new Date(iso));
  const normalize = s => s.toLowerCase().replace(/[\s.'’_-]/g, "");
  const sorters = {
    desc: (a, b) => b.survival - a.survival,
    asc: (a, b) => a.survival - b.survival,
    count: (a, b) => b.matches - a.matches,
    name: (a, b) => a.name.localeCompare(b.name, "ko")
  };
  let data, timer, panel, busy = false;
  const get = id => panel.querySelector("#" + id);

  function render() {
    const rows = data?.maps || [];
    const query = normalize(get("mapQuery").value);
    const min = Number(get("mapMin").value);
    const sort = sorters[get("mapSort").value];
    const filtered = rows.filter(m => m.matches >= min &&
      normalize([m.name, m.name_en, m.realm, m.realm_en].join(" ")).includes(query));
    filtered.sort((a,b) => sort(a,b) || sorters.count(a,b) || sorters.name(a,b));
    count.textContent = rows.length
      ? `맵 ${filtered.length} / ${rows.length}개 · 전체 ${rows.reduce((sum,m) => sum + m.matches, 0).toLocaleString("ko-KR")}경기` : "";
    get("mapPeriod").textContent = rows.length
      ? `패치 ${data.patch} · ${date(data.start).slice(0,-3)} ~ ${date(data.end).slice(0,-3)} (한국 시간)` : "";
    get("mapRefresh").disabled = busy;
    const status = get("mapStatus");
    status.classList.toggle("map-warning", !busy && !!data?.stale);
    status.textContent = (busy ? "최신 통계 조회 중…" :
      data?.stale ? "조회 실패 · 저장된 통계" : "최신 조회 완료") +
      (data?.updated ? ` · 마지막 성공 ${date(data.updated)}` : "");
    get("mapRows").innerHTML = filtered.map(m => `
      <tr><td><strong>${escape(m.name)}</strong><small>${escape([m.realm,m.name_en].filter(Boolean).join(" · "))}</small></td>
      <td><div class="map-meter"><span class="map-track" aria-hidden="true"><span style="width:${m.survival}%"></span></span>
        <strong>${m.survival.toFixed(2)}%</strong></div></td>
      <td>${m.kill_rate.toFixed(2)}%</td>
      <td>${m.matches.toLocaleString("ko-KR")}${m.matches < 30 ? '<small class="map-warning">표본 적음</small>' : ''}</td></tr>`).join("");
    get("mapEmpty").textContent = filtered.length ? "" : rows.length ? "조건에 맞는 맵이 없습니다."
      : busy ? "통계를 불러오는 중입니다." : "통계를 가져오지 못했습니다. 연결을 확인한 뒤 새로고침을 눌러 주세요.";
  }

  async function refresh() {
    if (!panel || busy || document.hidden) return;
    const owner = panel;
    busy = true;
    render();
    try {
      const response = await fetch("/maps", {cache: "no-store"});
      if (!response.ok) throw Error();
      const result = await response.json();
      if (owner !== panel) return;
      if (!result.maps?.length) throw Error();
      data = result;
    } catch {
      if (owner === panel) data = {...data, stale: true};
    } finally {
      if (owner === panel) {
        busy = false;
        render();
      }
    }
  }

  function close() {
    clearInterval(timer);
    document.removeEventListener("visibilitychange", refresh);
    panel = null;
    busy = false;
  }

  function open() {
    root.innerHTML = `<section id="mapPanel">
      <div class="map-head"><h2>맵별 생존율</h2><button class="btn" id="mapRefresh">↻ 새로고침</button></div>
      <div class="map-hint"><div id="mapPeriod"></div><div id="mapStatus" role="status"></div>
        <a href="https://nightlight.gg/maps" target="_blank" rel="noopener">NightLight ↗</a>에 업로드된 경기 기준 · 생존율 = 100% − 처치율<br>
        탭을 열 때와 5분마다 조회합니다. 수치는 NightLight가 집계를 갱신할 때 바뀝니다.</div>
      <div class="map-tools">
        <input type="search" id="mapQuery" aria-label="맵 또는 영역 검색" placeholder="맵 또는 영역 검색 · 한국어 / 영어">
        <select id="mapMin" aria-label="최소 경기 수"><option value="0">전체 경기 수</option><option value="30">30경기 이상</option><option value="100">100경기 이상</option><option value="200">200경기 이상</option></select>
        <select id="mapSort" aria-label="맵 정렬"><option value="desc">생존율 높은 순</option><option value="asc">생존율 낮은 순</option><option value="count">경기 많은 순</option><option value="name">가나다순</option></select>
      </div>
      <table class="map-table" aria-label="맵별 생존 통계"><thead><tr><th>맵 / 영역</th><th>생존율</th><th>처치율</th><th>경기 수</th></tr></thead>
        <tbody id="mapRows"></tbody></table><div id="mapEmpty" class="map-hint"></div>
        <div class="map-hint">30경기 미만은 표본이 적어 결과가 크게 달라질 수 있습니다.</div>
    </section>`;
    panel = root.querySelector("#mapPanel");
    get("mapQuery").oninput = get("mapSort").onchange = get("mapMin").onchange = render;
    get("mapRefresh").onclick = refresh;
    document.addEventListener("visibilitychange", refresh);
    timer = setInterval(refresh, 5 * 60 * 1000);
    const owner = panel;
    if (!data) fetch("/maps?cached=1").then(r => r.json()).then(snapshot => {
      if (panel === owner && busy && snapshot.maps?.length) { data = snapshot; render(); }
    }).catch(() => {});
    refresh();
  }
  return {open, close};
}
