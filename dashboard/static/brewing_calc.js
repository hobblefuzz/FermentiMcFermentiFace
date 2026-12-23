"use strict";
// #calc: calculators for a sample or a blend without a batch (sake/calc.py).
(() => {
  const kit = window.brewingKit;
  const { $, esc, fx, g3, fmtDate, api, fail, signed, numIn } = kit;

  // ───────────────────────────────────────── calculators (sake/calc.py)
  const QUICK_HELP = "A sample without a batch, nothing is stored. SG from the pycnometer, measured directly, or from a known SMV; "
    + "ABV from Brix and SG as for the moromi (with the calibration below), or as measured. Extract: dissolved solids without the alcohol; "
    + "original extract: extract plus what has been fermented. Acids: the NaOH used in the titration, converted to san-do for the sample volume and NaOH strength.";
  const BLEND_HELP = "Mix sake from tanks or batches, and water. Each row: volume and what was measured. Leave up to two volumes empty and set as many targets: "
    + "the empty volumes are solved so the blend meets them (e.g. the water to dilute a genshu to 15.5 %, or two sake to a target SMV and a total volume). "
    + "ABV, acidity and amino acidity mix by volume; the SMV through the specific gravity. Volumes are taken as additive "
    + "(alcohol and water shrink a little when mixed, so the real ABV ends slightly higher). Water counts as 0 for all values.";
  const BLEND_KEY = "fermenti.blend";
  const BLEND_COLS = [["abv", "ABV [%]", 0.1], ["smv", "SMV", 0.5], ["acidity", "Acidity", 0.05], ["amino", "Amino", 0.05]];

  async function calcView() {
    const vc = $("view-calc");
    const live = pageLive();
    const [ins, sources] = await Promise.all([api("GET", "/api/brewing/instruments"), api("GET", "/api/calc/sources")]);
    if (!live()) return;
    const t = ins.titration;
    vc.innerHTML = `
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Quick analysis</h2><span class="help" data-tip="${esc(QUICK_HELP)}">?</span></div></div>
        <div class="mform"><div class="mgroups">
          <div class="mgroup"><h3>Sample</h3>
            <label>Brix [°Bx] (refractometer)<input type="number" step="0.1" id="qBrix"></label>
            <label class="chk"><input type="radio" name="qMode" value="sg" checked> SG measured directly</label>
            <label class="chk"><input type="radio" name="qMode" value="flask"> Pycnometer</label>
            <label class="chk"><input type="radio" name="qMode" value="smv"> SMV known</label>
            <div id="qSgBox"><label>SG<input type="number" step="0.0001" id="qSg"></label></div>
            <div id="qFlaskBox" hidden>
              <label>Flask<select id="qFlask"><option value="">— weights below —</option>
                ${ins.flasks.map(x => `<option>${esc(x.name)}</option>`).join("")}</select></label>
              <label>Empty [g]<input type="number" step="0.001" id="qEmpty"></label>
              <label>With water [g]<input type="number" step="0.001" id="qWater"></label>
              <label>With sample [g]<input type="number" step="0.001" id="qSample"></label>
            </div>
            <div id="qSmvBox" hidden><label>SMV (nihonshu-do)<input type="number" step="0.5" id="qSmv"></label></div>
            <label>ABV measured [%] (optional)<input type="number" step="0.1" id="qAbv"></label>
          </div>
          <div class="mgroup"><h3>Calibration</h3>
            <label>Brix offset [°Bx]<input type="number" step="0.1" id="qBo" value="${ins.brix_offset}"></label>
            <label>ABV offset [%]<input type="number" step="0.1" id="qAo" value="${ins.abv_offset}"></label>
            <div class="sub">From Instruments; changes here are not stored.</div>
          </div>
          <div class="mgroup"><h3>Acids by titration</h3>
            <label>Sample [ml]<input type="number" step="1" min="0" id="qTs" value="${t.sample_ml}"></label>
            <label>NaOH [N]<input type="number" step="0.01" min="0" id="qTn" value="${t.naoh_n}"></label>
            <label>Acidity: NaOH used [ml]<input type="number" step="0.05" min="0" id="qAcidMl"></label>
            <label>Amino acidity: NaOH used [ml]<input type="number" step="0.05" min="0" id="qAminoMl"></label>
          </div>
        </div></div>
        <div class="stats" id="qOut"></div>
      </section>
      <section class="card">
        <div class="card-head"><div class="htitle"><h2>Blending</h2><span class="help" data-tip="${esc(BLEND_HELP)}">?</span></div>
          <div class="headbtns"><button id="bdAdd">+ Sake</button><button id="bdWater">+ Water</button>
            ${sources.length ? `<select id="bdSrc"><option value="">+ From a batch …</option>
              ${sources.map(x => `<option value="${x.batch_id}">${esc(x.name)}</option>`).join("")}</select>` : ""}
            <button id="bdClear">Clear</button></div></div>
        <div class="tablewrap"><table class="ptable blend">
          <thead><tr><th>Name</th><th>Volume [L]</th>${BLEND_COLS.map(c => `<th>${c[1]}</th>`).join("")}<th>Share</th><th></th></tr></thead>
          <tbody id="bdRows"></tbody>
          <tfoot>
            <tr class="target"><td>Target</td><td><input type="number" step="0.1" min="0" data-tg="volume_l" placeholder="–"></td>
              ${BLEND_COLS.map(c => `<td><input type="number" step="${c[2]}" data-tg="${c[0]}" placeholder="–"></td>`).join("")}<td></td><td></td></tr>
            <tr class="mix"><td>Blend</td><td id="bdMixV">–</td>${BLEND_COLS.map(c => `<td id="bdMix_${c[0]}">–</td>`).join("")}<td></td><td></td></tr>
          </tfoot>
        </table></div>
        <div id="bdMsg" class="hint"></div>
      </section>`;

    // quick analysis
    const qmode = () => vc.querySelector('input[name="qMode"]:checked').value;
    const tile = (lbl, val, sub) => `<div class="stat"><div class="lbl">${lbl}</div><div class="val">${val}</div><div class="sub">${sub || ""}</div></div>`;
    let qt = null, qno = 0;                            // qno: only the answer to the last input counts
    const quick = () => {
      clearTimeout(qt);
      qt = setTimeout(async () => {
        if (!live()) return;                           // another page is open by now
        const n = id => numIn($(id)), m = qmode();
        const body = { brix: n("qBrix"), abv: n("qAbv"), brix_offset: n("qBo"), abv_offset: n("qAo"),
                       acid_ml: n("qAcidMl"), amino_ml: n("qAminoMl"), titr_sample_ml: n("qTs"), titr_naoh_n: n("qTn") };
        if (m === "sg") body.sg = n("qSg");
        if (m === "smv") body.smv = n("qSmv");
        if (m === "flask") Object.assign(body, { flask_empty_g: n("qEmpty"), flask_water_g: n("qWater"), flask_sample_g: n("qSample") });
        try {
          const my = ++qno, r = await api("POST", "/api/calc/quick", body);
          if (!live() || my !== qno) return;
          const has = [r.sg, r.acidity, r.amino].some(x => x != null);
          $("qOut").innerHTML = !has ? `<p class="hint">${esc(r.hints.join(" "))}</p>` : [
            r.sg != null && tile("SG", r.sg.toFixed(4), r.sg_source),
            r.sg != null && tile("Baumé", fx(r.baume, 2), "°Bé"),
            r.sg != null && tile("SMV", signed(r.smv, 1), r.smv > 0 ? "drier" : r.smv < 0 ? "sweeter" : ""),
            r.abv != null && tile("ABV", `${fx(r.abv, 1)} %`, r.abv_source),
            r.extract != null && tile("Extract", fx(r.extract, 2), "g / 100 ml"),
            r.orig_extract != null && tile("Original extract", fx(r.orig_extract, 1), "°P"),
            r.alcohol_ww != null && tile("Alcohol", `${fx(r.alcohol_ww, 1)} %`, "by weight"),
            r.acidity != null && tile("Acidity", fx(r.acidity, 2), "san-do"),
            r.amino != null && tile("Amino acidity", fx(r.amino, 2), "amino-san-do"),
          ].filter(Boolean).join("") + (r.hints.length ? `<p class="hint">${esc(r.hints.join(" "))}</p>` : "");
        } catch (e) { fail(e); }
      }, 250);
    };
    vc.querySelectorAll('input[name="qMode"]').forEach(el => el.onchange = () => {
      $("qSgBox").hidden = qmode() !== "sg"; $("qFlaskBox").hidden = qmode() !== "flask"; $("qSmvBox").hidden = qmode() !== "smv"; quick();
    });
    $("qFlask").onchange = () => {
      const x = ins.flasks.find(f => f.name === $("qFlask").value);
      if (x) { $("qEmpty").value = g3(x.empty_g); $("qWater").value = g3(x.water_g); }
      quick();
    };
    vc.querySelectorAll(".mform input").forEach(el => el.addEventListener("input", quick));
    quick();

    // blending
    let st;
    try { st = JSON.parse(localStorage.getItem(BLEND_KEY)); } catch (e) { st = null; }
    if (!st || !Array.isArray(st.components)) st = { components: [{ name: "Sake 1" }, { name: "Water", water: true }], targets: {} };
    const save = () => { try { localStorage.setItem(BLEND_KEY, JSON.stringify(st)); } catch (e) { /* private mode */ } };
    const v = x => x == null ? "" : x;
    const rows = () => {
      $("bdRows").innerHTML = st.components.map((c, i) => `<tr data-i="${i}"${c.water ? ' class="water"' : ""}>
        <td><input class="nm" data-c="name" value="${esc(c.name || "")}"${c.from ? ` title="${esc(c.from)}"` : ""}></td>
        <td><input type="number" step="0.01" min="0" data-c="volume_l" value="${v(c.volume_l)}" placeholder="solve"><span class="solved" id="bdS${i}"></span></td>
        ${BLEND_COLS.map(([k, , step]) => c.water ? '<td class="dim">0</td>'
          : `<td><input type="number" step="${step}" data-c="${k}" value="${v(c[k])}"></td>`).join("")}
        <td class="out" id="bdP${i}"></td>
        <td><button class="x" data-del="${i}" title="Remove">✕</button></td></tr>`).join("")
        || `<tr><td colspan="${BLEND_COLS.length + 4}" class="hint">Add sake and water.</td></tr>`;
      $("bdRows").querySelectorAll("input[data-c]").forEach(el => el.oninput = () => {
        const c = st.components[+el.closest("tr").dataset.i], k = el.dataset.c;
        c[k] = k === "name" ? el.value : numIn(el);
        save(); blend();
      });
      $("bdRows").querySelectorAll("[data-del]").forEach(bt => bt.onclick = () => { st.components.splice(+bt.dataset.del, 1); save(); rows(); blend(); });
    };
    vc.querySelectorAll("[data-tg]").forEach(el => {
      el.value = v(st.targets[el.dataset.tg]);
      el.oninput = () => { st.targets[el.dataset.tg] = numIn(el); save(); blend(); };
    });
    let bt = null, bno = 0;
    const blend = () => {
      clearTimeout(bt);
      bt = setTimeout(async () => {
        try {
          const my = ++bno, r = await api("POST", "/api/calc/blend", { components: st.components, targets: st.targets });
          if (!live() || my !== bno) return;
          const tot = r.mix.volume_l;
          r.components.forEach((c, i) => {
            const s = $("bdS" + i), p = $("bdP" + i);
            if (s) s.textContent = r.solved.includes(i) ? `→ ${fx(c.volume_l, 3)}` : "";
            if (p) p.textContent = tot && c.volume_l != null ? `${fx(100 * c.volume_l / tot, 1)} %` : "";
          });
          $("bdMixV").textContent = tot ? fx(tot, 3) : "–";
          for (const [k] of BLEND_COLS) {
            const x = r.mix[k];
            $("bdMix_" + k).textContent = !tot || x == null ? "–" : k === "smv" ? signed(x, 1) : fx(x, 2);
          }
          const open = st.components.filter(c => c.volume_l == null).length;
          $("bdMsg").innerHTML = r.problems.length ? `<span class="warnc">${esc(r.problems.join(" "))}</span>`
            : !open && Object.values(st.targets).some(x => x != null) ? "Leave a volume empty to solve it for a target." : "";
        } catch (e) { fail(e); }
      }, 250);
    };
    $("bdAdd").onclick = () => { st.components.push({ name: `Sake ${st.components.filter(c => !c.water).length + 1}` }); save(); rows(); blend(); };
    $("bdWater").onclick = () => { st.components.push({ name: "Water", water: true }); save(); rows(); blend(); };
    $("bdClear").onclick = () => { st = { components: [{ name: "Sake 1" }, { name: "Water", water: true }], targets: {} };
      vc.querySelectorAll("[data-tg]").forEach(el => el.value = ""); save(); rows(); blend(); };
    if ($("bdSrc")) $("bdSrc").onchange = () => {
      const x = sources.find(s => s.batch_id === +$("bdSrc").value);
      $("bdSrc").value = "";
      if (!x) return;
      const L = x.latest, last = Math.max(0, ...Object.values(L).map(o => o.ts));
      const c = { name: x.name, batch_id: x.batch_id, volume_l: x.tank_l == null ? null : +x.tank_l.toFixed(3),
                  from: last ? `Values from the sake analyses up to ${fmtDate(last)}` : "No sake analysis yet" };
      for (const [k] of BLEND_COLS) c[k] = L[k] ? L[k].value : null;
      st.components.push(c); save(); rows(); blend();
    };
    rows();
    blend();
  }

  Object.assign(kit, { calcView });
})();
