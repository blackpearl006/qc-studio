"""First-person weapon viewmodels, dual-hand F-35/Walkie-Talkie props, Optical Sniper Scope & 3D HUD VFX."""

from __future__ import annotations

WEAPONS_HUD_JS = """\
// ---------- 3D Drone & Generic Node Overlay + First-Person Hands & 7 Weapons ----------
function computeDrone3DPos(target, timeSec, reducedMotion) {
  const t = reducedMotion ? 0 : timeSec;
  const ang = (target.phase || 0) + t * (target.speed || 0.25);
  const r = target.orbit_r || 1.38;
  const y = (target.orbit_y || 0) + Math.sin(ang * 2.0) * (reducedMotion ? 0 : 0.08);
  return [Math.cos(ang) * r, y, Math.sin(ang) * r];
}

function drawPreprocDronesAndGenericNodes(ctx, state, mats, width, height) {
  if (state.targetMode !== "preproc_drones" && state.targetMode !== "generic_multi") return [];
  const centerPr = projectPoint3D([0, 0, 0], mats, width, height);
  const hitList = [];
  const items = state.targets
    .map((t, i) => {
      const pos3 =
        state.targetMode === "preproc_drones"
          ? computeDrone3DPos(t, state.timeSec, state.reducedMotion)
          : t.pos || [1.2, 0, 0];
      const pr = projectPoint3D(pos3, mats, width, height);
      return { t, i, pos3, pr };
    })
    .sort((a, b) => b.pr.depth - a.pr.depth);

  for (const item of items) {
    const { t, i, pos3, pr } = item;
    const rating = state.ratingsMap[t.target_id];
    const hovered = state.hoveredIdx === i;
    const col = rating === "FAIL" ? "#ef4444" : rating === "UNCERTAIN" ? "#f59e0b" : t.color || "#38bdf8";
    const size = clamp(pr.scalePx * 0.14, 15, 28);

    ctx.save();
    ctx.strokeStyle = hovered || rating ? col : "rgba(148, 163, 184, 0.26)";
    ctx.lineWidth = hovered ? 1.8 : 1.0;
    ctx.setLineDash([4, 4]);
    ctx.beginPath();
    ctx.moveTo(centerPr.sx, centerPr.sy);
    ctx.lineTo(pr.sx, pr.sy);
    ctx.stroke();
    ctx.setLineDash([]);

    ctx.translate(pr.sx, pr.sy);
    const spin = state.reducedMotion ? 0 : state.timeSec * 1.4 + i;
    ctx.fillStyle = "rgba(10, 17, 34, 0.88)";
    ctx.strokeStyle = col;
    ctx.lineWidth = hovered ? 2.6 : 1.8;

    const arch = t.archetype || "node";
    if (arch === "crop_frame") {
      ctx.strokeRect(-size * 0.85, -size * 0.85, size * 1.7, size * 1.7);
      ctx.fillRect(-size * 0.55, -size * 0.55, size * 1.1, size * 1.1);
      ctx.strokeStyle = "#fff";
      ctx.beginPath();
      ctx.moveTo(-size, -size * 0.2);
      ctx.lineTo(size, -size * 0.2);
      ctx.stroke();
    } else if (arch === "ghost_rings") {
      ctx.beginPath();
      ctx.arc(-size * 0.24, 0, size * 0.72, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
      ctx.globalAlpha = 0.65;
      ctx.beginPath();
      ctx.arc(size * 0.30, 0, size * 0.72, 0, Math.PI * 2);
      ctx.stroke();
    } else if (arch === "gyro_jitter") {
      const jit = state.reducedMotion ? 0 : Math.sin(state.timeSec * 18 + i) * 2.2;
      ctx.translate(jit, 0);
      ctx.beginPath();
      ctx.ellipse(0, 0, size * 1.0, size * 0.45, spin, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.ellipse(0, 0, size * 1.0, size * 0.45, -spin, 0, Math.PI * 2);
      ctx.stroke();
      ctx.beginPath();
      ctx.arc(0, 0, size * 0.46, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    } else if (arch === "dipole_warp") {
      ctx.beginPath();
      ctx.moveTo(0, -size);
      ctx.lineTo(size * 0.9, 0);
      ctx.lineTo(0, size);
      ctx.lineTo(-size * 0.9, 0);
      ctx.closePath();
      ctx.fill();
      ctx.stroke();
    } else if (arch === "gibbs_dish") {
      for (const frac of [1.0, 0.68, 0.36]) {
        ctx.beginPath();
        ctx.arc(0, 0, size * frac, 0, Math.PI * 2);
        if (frac === 0.36) ctx.fill();
        ctx.stroke();
      }
    } else {
      ctx.beginPath();
      ctx.arc(0, 0, size * 0.78, 0, Math.PI * 2);
      ctx.fill();
      ctx.stroke();
    }

    if (hovered || rating) {
      ctx.strokeStyle = "#f8fafc";
      ctx.lineWidth = 1.6;
      const b = size * 1.12;
      ctx.strokeRect(-b, -b, b * 2, b * 2);
    }
    ctx.fillStyle = "#f8fafc";
    ctx.font = "700 10px system-ui, sans-serif";
    ctx.textAlign = "center";
    ctx.fillText(t.target_id, 0, size + 13);
    ctx.restore();

    hitList.push({ index: i, sx: pr.sx, sy: pr.sy, r: size * 1.25, depth: pr.depth, pos3 });
  }
  return hitList;
}

function makeLinearGrad(ctx, x0, y0, x1, y1, stops, fallback) {
  if (typeof ctx.createLinearGradient === "function") {
    const g = ctx.createLinearGradient(x0, y0, x1, y1);
    if (g && typeof g.addColorStop === "function") {
      for (const [pos, col] of stops) g.addColorStop(pos, col);
      return g;
    }
  }
  return fallback;
}

function drawTacticalGlove(ctx, x, y, scale, nv) {
  const cuffGrad = makeLinearGrad(
    ctx,
    x + 6 * scale,
    y + 42 * scale,
    x + 48 * scale,
    y - 10 * scale,
    nv
      ? [[0, "#0f294a"], [0.5, "#1e3a5f"], [1, "#0b1a30"]]
      : [[0, "#111827"], [0.5, "#1f2937"], [1, "#0b0f19"]],
    nv ? "#1e3a5f" : "#1f2937"
  );
  ctx.fillStyle = cuffGrad;
  ctx.beginPath();
  ctx.moveTo(x - 6 * scale, y + 6 * scale);
  ctx.lineTo(x + 28 * scale, y - 4 * scale);
  ctx.lineTo(x + 62 * scale, y + 64 * scale);
  ctx.lineTo(x + 12 * scale, y + 72 * scale);
  ctx.closePath();
  ctx.fill();

  ctx.fillStyle = nv ? "#0284c7" : "#374151";
  roundedRectPath(ctx, x - 4 * scale, y + 2 * scale, 34 * scale, 10 * scale, 4 * scale);
  ctx.fill();

  const gloveGrad = makeLinearGrad(
    ctx,
    x - 16 * scale,
    y - 18 * scale,
    x + 24 * scale,
    y + 10 * scale,
    nv
      ? [[0, "#38bdf8"], [0.55, "#0284c7"], [1, "#075985"]]
      : [[0, "#4b5563"], [0.5, "#273142"], [1, "#111827"]],
    nv ? "#0ea5e9" : "#334155"
  );
  ctx.fillStyle = gloveGrad;
  roundedRectPath(ctx, x - 16 * scale, y - 16 * scale, 40 * scale, 24 * scale, 7 * scale);
  ctx.fill();
  ctx.strokeStyle = "rgba(255,255,255,0.22)";
  ctx.lineWidth = 1.1;
  ctx.stroke();

  for (let f = 0; f < 3; f += 1) {
    const fx = x - 13 * scale + f * 9.5 * scale;
    ctx.fillStyle = nv ? "rgba(186, 230, 253, 0.45)" : "rgba(148, 163, 184, 0.28)";
    roundedRectPath(ctx, fx, y - 14 * scale, 7.5 * scale, 11 * scale, 3 * scale);
    ctx.fill();
  }
  ctx.fillStyle = gloveGrad;
  roundedRectPath(ctx, x - 18 * scale, y - 22 * scale, 15 * scale, 8 * scale, 4 * scale);
  ctx.fill();
}

function computeWeaponAimPose(width, height, cursorX, cursorY, recoil = 0, timeSec = 0, reducedMotion = false, f35CallLift = 0) {
  const nx = clamp(cursorX / Math.max(1, width) - 0.5, -0.5, 0.5);
  const ny = clamp(cursorY / Math.max(1, height) - 0.5, -0.5, 0.5);
  const swayX = reducedMotion ? 0 : Math.sin(timeSec * 1.9) * 3.4 + nx * -14;
  const swayY = reducedMotion ? 0 : Math.cos(timeSec * 3.8) * 2.2 + ny * -9;
  const scale = clamp(Math.min(width, height) / 410, 0.78, 1.16);
  // Positive aimYaw rotates weapons drawn along -X cleanly UP-LEFT (negative Y) toward the crosshair!
  const aimYaw = 0.46 + nx * 0.22 - ny * 0.14;
  const kickBack = recoil * 22 * scale;
  const kickPitch = recoil * 0.16;
  const baseX = width * 0.84 + swayX + Math.cos(aimYaw) * kickBack;
  const baseY = height * 0.90 + swayY + Math.sin(aimYaw) * kickBack + recoil * 6 * scale - f35CallLift * 24 * scale;
  const angle = aimYaw + kickPitch;
  return { baseX, baseY, aimYaw, kickPitch, angle, scale, nx, ny };
}

function transformWeaponLocalPoint(localPt, pose) {
  const c = Math.cos(pose.angle);
  const s = Math.sin(pose.angle);
  return [
    pose.baseX + (localPt[0] * c - localPt[1] * s) * pose.scale,
    pose.baseY + (localPt[0] * s + localPt[1] * c) * pose.scale,
  ];
}

function drawFirstPersonWeapon(ctx, state, width, height) {
  // Completely hide hip-fire weapon while looking through Optical Sniper Scope (ADS).
  if (state.scoped) {
    return [state.cursorX, state.cursorY];
  }

  const wId = state.equippedWeaponId;
  const nv = state.policy === "non_violent";
  const f35CallLift =
    wId === "f35" ? (state.heavyFx && state.heavyFx.weaponId === "f35" && state.heavyFx.age < 0.72 ? 1.0 : 0.35) : 0.0;
  const pose = computeWeaponAimPose(
    width,
    height,
    state.cursorX,
    state.cursorY,
    state.recoil,
    state.timeSec,
    state.reducedMotion,
    f35CallLift
  );

  ctx.save();
  ctx.translate(pose.baseX, pose.baseY);
  ctx.rotate(pose.angle);
  ctx.scale(pose.scale, pose.scale);

  const steelGrad = makeLinearGrad(
    ctx,
    -150,
    -26,
    -150,
    18,
    [[0, "#94a3b8"], [0.22, "#475569"], [0.58, "#1e293b"], [1, "#0b1120"]],
    "#334155"
  );
  const darkMetal = makeLinearGrad(
    ctx,
    -120,
    -22,
    -120,
    20,
    [[0, "#475569"], [0.35, "#1e293b"], [1, "#090e1a"]],
    "#1e293b"
  );
  const barrelGrad = makeLinearGrad(
    ctx,
    -170,
    -10,
    -170,
    6,
    [[0, "#e2e8f0"], [0.35, "#64748b"], [0.75, "#1e293b"], [1, "#0f172a"]],
    "#64748b"
  );

  let muzzleLocal = [-135, -12];

  if (wId === "pistol") {
    drawTacticalGlove(ctx, -18, 16, 0.82, nv);
    ctx.fillStyle = nv
      ? makeLinearGrad(ctx, -95, -24, -95, 6, [[0, "#fde68a"], [0.35, "#f59e0b"], [1, "#92400e"]], "#f59e0b")
      : steelGrad;
    ctx.beginPath();
    ctx.moveTo(22, -26);
    ctx.lineTo(-94, -18);
    ctx.lineTo(-96, -2);
    ctx.lineTo(24, 2);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.28)";
    ctx.lineWidth = 1.1;
    ctx.stroke();

    ctx.fillStyle = "rgba(248, 250, 252, 0.32)";
    ctx.beginPath();
    ctx.moveTo(18, -24);
    ctx.lineTo(-90, -17);
    ctx.lineTo(-90, -12);
    ctx.lineTo(18, -17);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(15,23,42,0.55)";
    ctx.lineWidth = 1.5;
    for (let s = 0; s < 5; s += 1) {
      ctx.beginPath();
      ctx.moveTo(10 - s * 6, -20);
      ctx.lineTo(8 - s * 6, -4);
      ctx.stroke();
    }

    ctx.fillStyle = "#090d16";
    ctx.fillRect(-38, -17, 20, 6);
    ctx.fillStyle = "#f59e0b";
    ctx.fillRect(-92, -22, 6, 4);
    ctx.fillRect(10, -29, 7, 4);
    ctx.fillStyle = "#111827";
    ctx.beginPath();
    ctx.moveTo(16, 0);
    ctx.lineTo(-82, -2);
    ctx.lineTo(-76, 8);
    ctx.lineTo(14, 14);
    ctx.closePath();
    ctx.fill();
    drawTacticalGlove(ctx, 6, 22, 0.92, nv);
    muzzleLocal = [-98, -10];
  } else if (wId === "rifle") {
    const isAK = !nv && state.rifleVariant === "ak47";
    drawTacticalGlove(ctx, -64, 16, 0.84, nv);

    if (isAK) {
      const walnutGrad = makeLinearGrad(
        ctx,
        -118,
        -16,
        -118,
        14,
        [[0, "#d97706"], [0.35, "#b45309"], [0.72, "#78350f"], [1, "#451a03"]],
        "#9a5828"
      );
      ctx.fillStyle = makeLinearGrad(ctx, -56, 8, -32, 66, [[0, "#475569"], [0.5, "#1e293b"], [1, "#0f172a"]], "#1e293b");
      ctx.beginPath();
      ctx.moveTo(-48, 4);
      ctx.lineTo(-26, 6);
      ctx.quadraticCurveTo(-36, 42, -58, 66);
      ctx.lineTo(-76, 58);
      ctx.quadraticCurveTo(-56, 36, -48, 4);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "rgba(255,255,255,0.14)";
      ctx.lineWidth = 1;
      ctx.stroke();

      ctx.fillStyle = walnutGrad;
      ctx.beginPath();
      ctx.moveTo(20, -18);
      ctx.lineTo(74, -8);
      ctx.lineTo(70, 26);
      ctx.lineTo(14, 12);
      ctx.closePath();
      ctx.fill();

      ctx.fillStyle = darkMetal;
      ctx.beginPath();
      ctx.moveTo(24, -22);
      ctx.lineTo(-64, -18);
      ctx.lineTo(-64, 8);
      ctx.lineTo(24, 12);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = "rgba(226, 232, 240, 0.22)";
      ctx.fillRect(-58, -17, 74, 4);

      ctx.fillStyle = walnutGrad;
      ctx.beginPath();
      ctx.moveTo(-64, -14);
      ctx.lineTo(-124, -11);
      ctx.lineTo(-122, 6);
      ctx.lineTo(-64, 7);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "rgba(254, 215, 170, 0.34)";
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.moveTo(-68, -9);
      ctx.lineTo(-118, -7);
      ctx.stroke();

      ctx.fillStyle = barrelGrad;
      ctx.fillRect(-144, -15, 22, 5);
      ctx.fillRect(-176, -8, 54, 8);
      ctx.fillStyle = "#334155";
      ctx.beginPath();
      ctx.moveTo(-162, -8);
      ctx.lineTo(-156, -24);
      ctx.lineTo(-149, -24);
      ctx.lineTo(-145, -8);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = "#f97316";
      ctx.fillRect(-154, -22, 3, 6);
      ctx.fillStyle = "#94a3b8";
      ctx.beginPath();
      ctx.moveTo(-176, -9);
      ctx.lineTo(-188, -10);
      ctx.lineTo(-184, 1);
      ctx.lineTo(-176, 1);
      ctx.closePath();
      ctx.fill();
      muzzleLocal = [-190, -5];
    } else if (nv) {
      const labGrad = makeLinearGrad(ctx, -160, -22, -160, 14, [[0, "#fda4af"], [0.4, "#e11d48"], [1, "#881337"]], "#be123c");
      ctx.fillStyle = labGrad;
      ctx.beginPath();
      ctx.moveTo(32, -24);
      ctx.lineTo(-148, -14);
      ctx.lineTo(-148, 4);
      ctx.lineTo(32, 12);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "#fecdd3";
      ctx.lineWidth = 1.2;
      ctx.stroke();
      ctx.fillStyle = "#38bdf8";
      for (let r = 0; r < 3; r += 1) {
        ctx.fillRect(-144 + r * 14, -15, 4, 20);
      }
      muzzleLocal = [-156, -5];
    } else {
      ctx.fillStyle = "#111827";
      ctx.beginPath();
      ctx.moveTo(-42, 6);
      ctx.lineTo(-22, 6);
      ctx.lineTo(-28, 52);
      ctx.lineTo(-48, 50);
      ctx.closePath();
      ctx.fill();

      ctx.fillStyle = darkMetal;
      ctx.beginPath();
      ctx.moveTo(32, -22);
      ctx.lineTo(-68, -19);
      ctx.lineTo(-68, 9);
      ctx.lineTo(32, 13);
      ctx.closePath();
      ctx.fill();
      ctx.strokeStyle = "rgba(148,163,184,0.28)";
      ctx.lineWidth = 1;
      ctx.stroke();

      ctx.fillStyle = steelGrad;
      ctx.beginPath();
      ctx.moveTo(-68, -18);
      ctx.lineTo(-140, -14);
      ctx.lineTo(-140, 6);
      ctx.lineTo(-68, 8);
      ctx.closePath();
      ctx.fill();
      ctx.fillStyle = "#090e1a";
      for (let v = 0; v < 5; v += 1) {
        ctx.fillRect(-78 - v * 12, -10, 7, 6);
        ctx.fillRect(-78 - v * 12, -20, 5, 3);
      }

      ctx.fillStyle = barrelGrad;
      ctx.fillRect(-182, -8, 44, 7);
      ctx.fillStyle = "#cbd5e1";
      ctx.fillRect(-190, -10, 10, 11);

      ctx.fillStyle = "#0f172a";
      roundedRectPath(ctx, -38, -42, 42, 22, 4);
      ctx.fill();
      ctx.strokeStyle = "#38bdf8";
      ctx.lineWidth = 1.4;
      ctx.stroke();
      ctx.fillStyle = "rgba(56, 189, 248, 0.28)";
      ctx.fillRect(-33, -38, 32, 14);
      ctx.fillStyle = "#ef4444";
      ctx.beginPath();
      ctx.arc(-17, -31, 3.2, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "rgba(239, 68, 68, 0.7)";
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.arc(-17, -31, 6.5, 0, Math.PI * 2);
      ctx.stroke();
      muzzleLocal = [-194, -5];
    }
    drawTacticalGlove(ctx, 10, 22, 0.94, nv);
  } else if (wId === "sniper") {
    drawTacticalGlove(ctx, -68, 16, 0.84, nv);

    ctx.strokeStyle = "#64748b";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(-124, 6);
    ctx.lineTo(-162, 18);
    ctx.moveTo(-120, 8);
    ctx.lineTo(-154, 24);
    ctx.stroke();

    ctx.fillStyle = nv
      ? makeLinearGrad(ctx, -90, -20, -90, 12, [[0, "#38bdf8"], [0.5, "#0284c7"], [1, "#0c4a6e"]], "#0284c7")
      : darkMetal;
    ctx.beginPath();
    ctx.moveTo(42, -20);
    ctx.lineTo(-116, -15);
    ctx.lineTo(-116, 7);
    ctx.lineTo(42, 13);
    ctx.closePath();
    ctx.fill();

    ctx.strokeStyle = "#e2e8f0";
    ctx.lineWidth = 3;
    ctx.beginPath();
    ctx.moveTo(-4, -8);
    ctx.lineTo(4, 6);
    ctx.stroke();
    ctx.fillStyle = "#cbd5e1";
    ctx.beginPath();
    ctx.arc(5, 8, 4.5, 0, Math.PI * 2);
    ctx.fill();

    ctx.fillStyle = barrelGrad;
    ctx.beginPath();
    ctx.moveTo(-114, -12);
    ctx.lineTo(-206, -9);
    ctx.lineTo(-206, -2);
    ctx.lineTo(-114, 1);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(15, 23, 42, 0.65)";
    ctx.lineWidth = 1.2;
    ctx.beginPath();
    ctx.moveTo(-118, -6);
    ctx.lineTo(-200, -5);
    ctx.stroke();
    ctx.fillStyle = "#38bdf8";
    roundedRectPath(ctx, -220, -13, 18, 15, 2);
    ctx.fill();
    ctx.fillStyle = "#0f172a";
    ctx.fillRect(-216, -10, 4, 9);
    ctx.fillRect(-209, -10, 4, 9);

    ctx.fillStyle = "#334155";
    ctx.fillRect(-68, -22, 8, 8);
    ctx.fillRect(-22, -23, 8, 8);
    const scopeGrad = makeLinearGrad(ctx, -104, -46, -104, -22, [[0, "#64748b"], [0.35, "#1e293b"], [1, "#020617"]], "#0f172a");
    ctx.fillStyle = scopeGrad;
    ctx.beginPath();
    ctx.moveTo(4, -44);
    ctx.lineTo(-102, -48);
    ctx.lineTo(-102, -22);
    ctx.lineTo(4, -24);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "#38bdf8";
    ctx.lineWidth = 1.5;
    ctx.stroke();
    ctx.fillStyle = "#475569";
    ctx.fillRect(-48, -53, 14, 7);
    const lensGlow = ctx.createRadialGradient(-102, -35, 2, -102, -35, 13);
    if (lensGlow && typeof lensGlow.addColorStop === "function") {
      lensGlow.addColorStop(0, "rgba(224, 242, 254, 0.95)");
      lensGlow.addColorStop(0.45, "rgba(56, 189, 248, 0.72)");
      lensGlow.addColorStop(1, "rgba(56, 189, 248, 0)");
      ctx.fillStyle = lensGlow;
    } else {
      ctx.fillStyle = "#38bdf8";
    }
    ctx.beginPath();
    ctx.arc(-102, -35, 12, 0, Math.PI * 2);
    ctx.fill();
    drawTacticalGlove(ctx, 12, 22, 0.94, nv);
    muzzleLocal = [-224, -6];
  } else if (wId === "bazooka") {
    const tubeGrad = makeLinearGrad(
      ctx,
      -165,
      -34,
      -165,
      14,
      nv
        ? [[0, "#38bdf8"], [0.4, "#0369a1"], [1, "#082f49"]]
        : [[0, "#6b7d5c"], [0.35, "#3f4f3c"], [0.8, "#263124"], [1, "#141a13"]],
      nv ? "#0369a1" : "#3f4f3c"
    );
    ctx.fillStyle = tubeGrad;
    ctx.beginPath();
    ctx.moveTo(48, -36);
    ctx.lineTo(-162, -26);
    ctx.lineTo(-162, 8);
    ctx.lineTo(48, 16);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.22)";
    ctx.lineWidth = 1.2;
    ctx.stroke();
    ctx.fillStyle = nv ? "#7dd3fc" : "#f97316";
    ctx.fillRect(-162, -26, 14, 34);
    ctx.fillStyle = "#1e293b";
    ctx.fillRect(-114, -27, 10, 35);
    ctx.fillStyle = nv ? "#bae6fd" : "#ef4444";
    ctx.beginPath();
    ctx.moveTo(-162, -21);
    ctx.lineTo(-182, -9);
    ctx.lineTo(-162, 3);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = nv ? "#7dd3fc" : "#fb923c";
    ctx.lineWidth = 2;
    ctx.beginPath();
    ctx.arc(-84, -36, 9, 0, Math.PI * 2);
    ctx.stroke();
    drawTacticalGlove(ctx, -32, 20, 0.92, nv);
    muzzleLocal = [-186, -9];
  } else if (wId === "tank") {
    const armorGrad = makeLinearGrad(
      ctx,
      -120,
      -34,
      -120,
      24,
      nv
        ? [[0, "#67e8f9"], [0.4, "#0e7490"], [1, "#083344"]]
        : [[0, "#9ca3af"], [0.35, "#4b5563"], [0.8, "#1f2937"], [1, "#111827"]],
      nv ? "#0e7490" : "#374151"
    );
    ctx.fillStyle = armorGrad;
    ctx.beginPath();
    ctx.moveTo(56, -38);
    ctx.lineTo(-82, -32);
    ctx.lineTo(-96, -16);
    ctx.lineTo(-96, 16);
    ctx.lineTo(56, 26);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "rgba(255,255,255,0.22)";
    ctx.lineWidth = 1.4;
    ctx.stroke();
    ctx.fillStyle = barrelGrad;
    ctx.beginPath();
    ctx.moveTo(-90, -18);
    ctx.lineTo(-206, -13);
    ctx.lineTo(-206, 5);
    ctx.lineTo(-90, 10);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = armorGrad;
    roundedRectPath(ctx, -158, -21, 34, 34, 6);
    ctx.fill();
    ctx.fillStyle = nv ? "#cffafe" : "#eab308";
    ctx.fillRect(-212, -16, 12, 24);
    drawTacticalGlove(ctx, 10, 26, 0.92, nv);
    muzzleLocal = [-216, -4];
  } else if (wId === "torpedo") {
    const hydroGrad = makeLinearGrad(ctx, -160, -30, -160, 16, [[0, "#38bdf8"], [0.25, "#0f172a"], [0.8, "#020617"], [1, "#083344"]], "#0f172a");
    ctx.fillStyle = hydroGrad;
    ctx.beginPath();
    ctx.moveTo(44, -32);
    ctx.lineTo(-162, -24);
    ctx.lineTo(-162, 10);
    ctx.lineTo(44, 18);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "#22d3ee";
    ctx.lineWidth = 2;
    ctx.stroke();
    for (let ring = 0; ring < 4; ring += 1) {
      ctx.fillStyle = ring % 2 === 0 ? "#22d3ee" : "#0891b2";
      ctx.fillRect(-146 + ring * 26, -24, 6, 35);
    }
    drawTacticalGlove(ctx, -16, 22, 0.92, nv);
    muzzleLocal = [-172, -7];
  } else {
    // F-35 Tactical Target Designator Console / Orbital Clean-Sweep Controller (pairs with lifted left-hand Walkie-Talkie!).
    const padGrad = makeLinearGrad(ctx, -84, -56, 24, 20, [[0, "#334155"], [0.5, "#1e293b"], [1, "#090e1a"]], "#1e293b");
    ctx.fillStyle = padGrad;
    roundedRectPath(ctx, -88, -56, 108, 74, 10);
    ctx.fill();
    ctx.strokeStyle = nv ? "#38bdf8" : "#ec4899";
    ctx.lineWidth = 2.2;
    ctx.stroke();
    ctx.fillStyle = nv ? "rgba(14, 165, 233, 0.24)" : "rgba(236, 72, 153, 0.24)";
    ctx.fillRect(-78, -46, 88, 46);
    ctx.strokeStyle = nv ? "#7dd3fc" : "#f472b6";
    ctx.lineWidth = 1.3;
    ctx.beginPath();
    ctx.arc(-34, -23, 15, 0, Math.PI * 2);
    ctx.moveTo(-54, -23);
    ctx.lineTo(-14, -23);
    ctx.moveTo(-34, -41);
    ctx.lineTo(-34, -5);
    ctx.stroke();
    // Twin laser emitter optics at top-left edge
    ctx.fillStyle = nv ? "#38bdf8" : "#f43f5e";
    ctx.beginPath();
    ctx.arc(-80, -56, 5.5, 0, Math.PI * 2);
    ctx.arc(-64, -56, 4.0, 0, Math.PI * 2);
    ctx.fill();
    drawTacticalGlove(ctx, 8, 22, 0.94, nv);
    muzzleLocal = [-80, -58];
  }

  if (state.muzzleFlash > 0.05) {
    const rad = 26 + state.muzzleFlash * 50;
    const fg = ctx.createRadialGradient(muzzleLocal[0], muzzleLocal[1], 2, muzzleLocal[0], muzzleLocal[1], rad);
    if (fg && typeof fg.addColorStop === "function") {
      fg.addColorStop(0, "#ffffff");
      fg.addColorStop(0.32, nv ? "rgba(56, 189, 248, 0.92)" : "rgba(254, 240, 138, 0.95)");
      fg.addColorStop(0.68, nv ? "rgba(14, 165, 233, 0.45)" : "rgba(249, 115, 22, 0.55)");
      fg.addColorStop(1, "rgba(249, 115, 22, 0)");
      ctx.fillStyle = fg;
    } else {
      ctx.fillStyle = nv ? "#38bdf8" : "#fde047";
    }
    ctx.beginPath();
    ctx.arc(muzzleLocal[0], muzzleLocal[1], rad, 0, Math.PI * 2);
    ctx.fill();
  }

  ctx.restore();
  return transformWeaponLocalPoint(muzzleLocal, pose);
}

function drawWalkieTalkieProp(ctx, state, width, height) {
  const lift = state.walkieLift;
  const nv = state.policy === "non_violent";
  const isF35Call = state.equippedWeaponId === "f35" || Boolean(state.heavyFx && state.heavyFx.weaponId === "f35");
  const x = 16 + lift * 10;
  const y = height - 66 - lift * 66;
  const w = 68;
  const h = 92;

  ctx.save();
  ctx.translate(x, y);
  if (lift > 0.08) {
    ctx.rotate(lift * 0.12);
  }

  // Sculpted gloved left hand lifting the Walkie-Talkie during PTT or F-35 airstrike call-in.
  if (lift > 0.12) {
    ctx.save();
    ctx.globalAlpha = clamp(lift * 1.4, 0, 1);
    ctx.fillStyle = nv ? "#1e3a5f" : "#1f2937";
    ctx.beginPath();
    ctx.moveTo(4, h - 18);
    ctx.lineTo(w - 6, h - 14);
    ctx.lineTo(w - 16, h + 74);
    ctx.lineTo(-16, h + 70);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = nv ? "#0284c7" : "#374151";
    roundedRectPath(ctx, -4, h - 22, w + 8, 22, 7);
    ctx.fill();
    ctx.restore();
  }

  // Antenna + F-35 uplink beacon glow
  ctx.strokeStyle = "#94a3b8";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.moveTo(14, 0);
  ctx.lineTo(14, -26 - lift * 8);
  ctx.stroke();
  if (isF35Call || state.isRecording) {
    ctx.fillStyle = state.isRecording ? "#ef4444" : nv ? "#38bdf8" : "#ec4899";
    ctx.beginPath();
    ctx.arc(14, -26 - lift * 8, 4.2, 0, Math.PI * 2);
    ctx.fill();
  }

  // Radio chassis
  ctx.fillStyle = "#0f172a";
  ctx.strokeStyle = state.isRecording ? "#ef4444" : isF35Call ? (nv ? "#38bdf8" : "#ec4899") : "rgba(148, 163, 184, 0.45)";
  ctx.lineWidth = state.isRecording || isF35Call ? 2.2 : 1.4;
  roundedRectPath(ctx, 0, 0, w, h, 9);
  ctx.fill();
  ctx.stroke();

  // TX LED
  ctx.fillStyle = state.isRecording ? "#ef4444" : isF35Call ? (nv ? "#38bdf8" : "#f472b6") : "#10b981";
  ctx.beginPath();
  ctx.arc(54, 12, 4.5, 0, Math.PI * 2);
  ctx.fill();
  if (state.isRecording || isF35Call) {
    ctx.fillStyle = state.isRecording ? "rgba(239, 68, 68, 0.35)" : "rgba(236, 72, 153, 0.30)";
    ctx.beginPath();
    ctx.arc(54, 12, 10, 0, Math.PI * 2);
    ctx.fill();
  }

  // Real-time VU Waveform LCD
  ctx.fillStyle = "#040812";
  ctx.fillRect(8, 22, w - 16, 26);
  ctx.strokeStyle = state.isRecording ? "#f97316" : isF35Call ? (nv ? "#38bdf8" : "#f472b6") : "#38bdf8";
  ctx.lineWidth = 1.5;
  ctx.beginPath();
  const bars = state.vuHistory;
  for (let i = 0; i < bars.length; i += 1) {
    const bx = 10 + (i / Math.max(1, bars.length - 1)) * (w - 20);
    const amp = state.isRecording
      ? clamp(bars[i] * 26, 1.5, 11)
      : isF35Call
        ? 3.5 + Math.abs(Math.sin(state.timeSec * 8 + i * 0.7)) * 5.0
        : 1.5;
    const by = 35 + (i % 2 === 0 ? -amp : amp);
    if (i === 0) ctx.moveTo(bx, by);
    else ctx.lineTo(bx, by);
  }
  ctx.stroke();

  ctx.fillStyle = "#cbd5e1";
  ctx.font = "700 9px system-ui, sans-serif";
  ctx.textAlign = "center";
  const label = state.isRecording ? `TX ${state.recElapsedSec.toFixed(1)}s` : isF35Call ? "AIRLINK" : "RADIO [T]";
  ctx.fillText(label, w / 2, 64);

  ctx.restore();
}

function drawSniperOpticalScope(ctx, sourceCanvas, state, width, height) {
  if (!state.scoped) return;
  const cx = state.cursorX;
  const cy = state.cursorY;
  const scopeR = Math.min(width, height) * 0.31;
  const zoom = 3.5;

  ctx.save();
  ctx.fillStyle = "rgba(2, 6, 15, 0.78)";
  ctx.beginPath();
  ctx.rect(0, 0, width, height);
  ctx.arc(cx, cy, scopeR, 0, Math.PI * 2, true);
  ctx.fill();

  ctx.save();
  ctx.beginPath();
  ctx.arc(cx, cy, scopeR, 0, Math.PI * 2);
  ctx.clip();
  const srcW = sourceCanvas.width;
  const srcH = sourceCanvas.height;
  const dprX = srcW / Math.max(1, width);
  const dprY = srcH / Math.max(1, height);
  const sampleW = (scopeR * 2) / zoom;
  const sampleH = (scopeR * 2) / zoom;
  try {
    ctx.drawImage(
      sourceCanvas,
      (cx - sampleW / 2) * dprX,
      (cy - sampleH / 2) * dprY,
      sampleW * dprX,
      sampleH * dprY,
      cx - scopeR,
      cy - scopeR,
      scopeR * 2,
      scopeR * 2
    );
  } catch (_err) {
    // Ignore drawImage errors on 0-sized canvas.
  }

  ctx.fillStyle = state.xrayActive ? "rgba(14, 165, 233, 0.08)" : "rgba(16, 185, 129, 0.05)";
  ctx.fillRect(cx - scopeR, cy - scopeR, scopeR * 2, scopeR * 2);

  ctx.strokeStyle = "rgba(125, 211, 252, 0.85)";
  ctx.lineWidth = 1.1;
  ctx.beginPath();
  ctx.moveTo(cx - scopeR, cy);
  ctx.lineTo(cx - 8, cy);
  ctx.moveTo(cx + 8, cy);
  ctx.lineTo(cx + scopeR, cy);
  ctx.moveTo(cx, cy - scopeR);
  ctx.lineTo(cx, cy - 8);
  ctx.moveTo(cx, cy + 8);
  ctx.lineTo(cx, cy + scopeR);
  ctx.stroke();

  for (let m = -3; m <= 3; m += 1) {
    if (m === 0) continue;
    const off = m * (scopeR * 0.22);
    ctx.beginPath();
    ctx.arc(cx + off, cy, 2, 0, Math.PI * 2);
    ctx.arc(cx, cy + off, 2, 0, Math.PI * 2);
    ctx.fillStyle = "#38bdf8";
    ctx.fill();
  }
  ctx.fillStyle = "#ef4444";
  ctx.beginPath();
  ctx.arc(cx, cy, 2.5, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();

  ctx.strokeStyle = "#38bdf8";
  ctx.lineWidth = 3;
  ctx.beginPath();
  ctx.arc(cx, cy, scopeR, 0, Math.PI * 2);
  ctx.stroke();

  const tag = state.xrayActive ? "OPTIC 3.5x · X-RAY ISOLATION" : "OPTIC 3.5x · PINPOINT LOCK";
  ctx.font = "700 9.5px monospace";
  const tagW = Math.min(width - 16, ctx.measureText(tag).width + 18);
  const tagX = clamp(cx - tagW / 2, 8, width - tagW - 8);
  const tagY = clamp(cy - scopeR - 22, 6, height - 30);
  ctx.fillStyle = "rgba(4, 10, 22, 0.88)";
  ctx.strokeStyle = "rgba(56, 189, 248, 0.65)";
  ctx.lineWidth = 1.2;
  roundedRectPath(ctx, tagX, tagY, tagW, 18, 9);
  ctx.fill();
  ctx.stroke();
  ctx.fillStyle = "#bae6fd";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(tag, tagX + tagW / 2, tagY + 9);

  if (state.hoveredTarget) {
    const t = state.hoveredTarget;
    const rating = state.ratingsMap[t.target_id];
    const statusSuffix = rating ? ` [${rating}]` : "";
    const lockLine = `${formatTargetCalloutTitle(t, " · ")}${statusSuffix}`;
    let fontSize = 9.5;
    ctx.font = `700 ${fontSize}px monospace`;
    let textW = ctx.measureText(lockLine).width;
    const maxPillW = Math.max(120, width - 20);
    while (textW + 18 > maxPillW && fontSize > 7.5) {
      fontSize -= 0.5;
      ctx.font = `700 ${fontSize}px monospace`;
      textW = ctx.measureText(lockLine).width;
    }
    const pillW = Math.min(maxPillW, textW + 18);
    const pillX = clamp(cx - pillW / 2, 8, width - pillW - 8);
    const pillY = clamp(cy + scopeR + 6, 26, height - 24);
    ctx.fillStyle = "rgba(4, 10, 22, 0.92)";
    ctx.strokeStyle = rating === "FAIL" ? "#ef4444" : rating === "UNCERTAIN" ? "#f59e0b" : "#38bdf8";
    ctx.lineWidth = 1.3;
    roundedRectPath(ctx, pillX, pillY, pillW, 19, 9);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = rating === "FAIL" ? "#fecaca" : rating === "UNCERTAIN" ? "#fde68a" : "#e0f2fe";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(lockLine, pillX + pillW / 2, pillY + 9.5);
  }
  ctx.restore();
}

function drawAnatomicalCompass(ctx, mats, width, height) {
  const axes = [
    { label: "L", pos: [-1.18, 0, 0], color: "#60a5fa" },
    { label: "R", pos: [1.18, 0, 0], color: "#f472b6" },
    { label: "A", pos: [0, 0, 1.38], color: "#34d399" },
    { label: "P", pos: [0, 0, -1.38], color: "#94a3b8" },
    { label: "S", pos: [0, 1.08, 0], color: "#fde047" },
    { label: "I", pos: [0, -1.02, 0], color: "#94a3b8" },
  ];
  ctx.save();
  ctx.font = "700 10px monospace";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  for (const ax of axes) {
    const pr = projectPoint3D(ax.pos, mats, width, height);
    if (pr.sx < 14 || pr.sx > width - 14 || pr.sy < 14 || pr.sy > height - 24) continue;
    ctx.globalAlpha = clamp(1.15 - pr.depth * 0.16, 0.25, 0.85);
    ctx.fillStyle = ax.color;
    ctx.fillText(ax.label, pr.sx, pr.sy);
  }
  ctx.restore();
}

function drawHeavySpecialVfx(ctx, state, width, height) {
  const fx = state.heavyFx;
  if (!fx || fx.age >= fx.duration) return;
  const p = clamp(fx.age / fx.duration, 0, 1);
  const nv = state.policy === "non_violent";
  const mz = state.lastMuzzlePos || [width * 0.72, height * 0.78];

  ctx.save();
  if (fx.weaponId === "f35") {
    if (p < 0.72) {
      const beamAlpha = 1.0 - p * 0.8;
      const walkieTipX = 30 + state.walkieLift * 14;
      const walkieTipY = height - 92 - state.walkieLift * 74;
      ctx.strokeStyle = nv ? `rgba(56, 189, 248, ${beamAlpha})` : `rgba(244, 63, 94, ${beamAlpha})`;
      ctx.lineWidth = 2.0;
      ctx.setLineDash([6, 4]);
      ctx.beginPath();
      ctx.moveTo(walkieTipX, walkieTipY);
      ctx.lineTo(fx.tx, fx.ty);
      ctx.moveTo(mz[0], mz[1]);
      ctx.lineTo(fx.tx, fx.ty);
      ctx.stroke();
      ctx.setLineDash([]);

      const lr = 28 * (1 - p * 0.35);
      ctx.save();
      ctx.translate(fx.tx, fx.ty);
      ctx.rotate(p * 3.2);
      ctx.strokeStyle = nv ? "#38bdf8" : "#f43f5e";
      ctx.lineWidth = 2;
      ctx.beginPath();
      ctx.arc(0, 0, lr, 0, Math.PI * 2);
      ctx.moveTo(-lr - 12, 0);
      ctx.lineTo(lr + 12, 0);
      ctx.moveTo(0, -lr - 12);
      ctx.lineTo(0, lr + 12);
      ctx.stroke();
      ctx.restore();
    }

    const jetX = lerp(-90, width + 120, p);
    const jetY = lerp(height * 0.25, height * 0.08, p);
    const jetAng = Math.atan2(height * -0.17, width + 210);

    ctx.strokeStyle = "rgba(226, 232, 240, 0.42)";
    ctx.lineWidth = 1.8;
    ctx.beginPath();
    ctx.moveTo(jetX - 210, jetY + 12);
    ctx.lineTo(jetX - 18, jetY - 14);
    ctx.moveTo(jetX - 210, jetY + 40);
    ctx.lineTo(jetX - 18, jetY + 16);
    ctx.stroke();

    for (let s = 0; s < 3; s += 1) {
      const sp = clamp((p - 0.12 - s * 0.08) / 0.40, 0, 1);
      if (sp > 0 && sp < 1) {
        const mx = lerp(jetX - 20, fx.tx + (s - 1) * 28, sp);
        const my = lerp(jetY + 10, fx.ty + (s - 1) * 14, sp);
        ctx.strokeStyle = nv ? "rgba(125, 211, 252, 0.78)" : "rgba(253, 224, 71, 0.9)";
        ctx.lineWidth = 3.0;
        ctx.beginPath();
        ctx.moveTo(mx - 22, my - 18);
        ctx.lineTo(mx, my);
        ctx.stroke();
        ctx.fillStyle = "#ffffff";
        ctx.beginPath();
        ctx.arc(mx, my, 3.2, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    if (p > 0.42) {
      const bp = clamp((p - 0.42) / 0.58, 0, 1);
      const rad = bp * Math.min(width, height) * 0.54;
      ctx.strokeStyle = nv ? `rgba(56, 189, 248, ${1 - bp})` : `rgba(249, 115, 22, ${1 - bp})`;
      ctx.lineWidth = 4 * (1 - bp) + 1;
      ctx.beginPath();
      ctx.arc(fx.tx, fx.ty, rad, 0, Math.PI * 2);
      ctx.stroke();
    }

    ctx.save();
    ctx.translate(jetX, jetY);
    ctx.rotate(jetAng);
    const flameLen = 28 + Math.sin(p * 60) * 7;
    ctx.fillStyle = nv ? "rgba(56, 189, 248, 0.88)" : "rgba(249, 115, 22, 0.92)";
    ctx.beginPath();
    ctx.moveTo(-24, -5);
    ctx.lineTo(-24 - flameLen, -3);
    ctx.lineTo(-24, -1);
    ctx.moveTo(-24, 1);
    ctx.lineTo(-24 - flameLen, 3);
    ctx.lineTo(-24, 5);
    ctx.closePath();
    ctx.fill();
    ctx.fillStyle = "#e0f2fe";
    ctx.fillRect(-32, -3.5, 9, 7);

    ctx.fillStyle = nv ? "#38bdf8" : "#cbd5e1";
    ctx.beginPath();
    ctx.moveTo(36, 0);
    ctx.lineTo(12, -5);
    ctx.lineTo(-10, -24);
    ctx.lineTo(-18, -22);
    ctx.lineTo(-14, -7);
    ctx.lineTo(-26, -12);
    ctx.lineTo(-28, -5);
    ctx.lineTo(-24, 0);
    ctx.lineTo(-28, 5);
    ctx.lineTo(-26, 12);
    ctx.lineTo(-14, 7);
    ctx.lineTo(-18, 22);
    ctx.lineTo(-10, 24);
    ctx.lineTo(12, 5);
    ctx.closePath();
    ctx.fill();
    ctx.strokeStyle = "#475569";
    ctx.lineWidth = 1;
    ctx.stroke();
    ctx.fillStyle = "#fbbf24";
    ctx.beginPath();
    ctx.ellipse(14, 0, 7, 2.5, 0, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  } else if (fx.weaponId === "torpedo") {
    const streakT = clamp(p / 0.44, 0, 1);
    const sx = lerp(mz[0], fx.tx, streakT);
    const sy = lerp(mz[1], fx.ty, streakT);
    if (streakT < 1) {
      ctx.strokeStyle = "rgba(34, 211, 238, 0.85)";
      ctx.lineWidth = 5;
      ctx.beginPath();
      ctx.moveTo(mz[0], mz[1]);
      ctx.lineTo(sx, sy);
      ctx.stroke();
      for (let b = 1; b <= 6; b += 1) {
        const bt = streakT * (b / 7);
        const bx = lerp(mz[0], fx.tx, bt);
        const by = lerp(mz[1], fx.ty, bt);
        ctx.strokeStyle = `rgba(165, 243, 252, ${0.7 - bt * 0.4})`;
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.arc(bx, by, 3 + (1 - bt) * 8, 0, Math.PI * 2);
        ctx.stroke();
      }
      ctx.fillStyle = "#e0f2fe";
      ctx.beginPath();
      ctx.arc(sx, sy, 5, 0, Math.PI * 2);
      ctx.fill();
    }
    const r = p * Math.max(width, height) * 0.62;
    for (const scaleR of [1.0, 0.68, 0.38]) {
      ctx.strokeStyle = `rgba(6, 182, 212, ${(1 - p) * scaleR})`;
      ctx.lineWidth = 4 * (1 - p) + 1;
      ctx.beginPath();
      ctx.arc(fx.tx, fx.ty, r * scaleR, 0, Math.PI * 2);
      ctx.stroke();
    }
  } else if (fx.weaponId === "bazooka") {
    if (p < 0.25) {
      const bf = 1 - p / 0.25;
      ctx.fillStyle = nv ? `rgba(125, 211, 252, ${bf * 0.65})` : `rgba(251, 146, 60, ${bf * 0.72})`;
      ctx.beginPath();
      ctx.arc(width * 0.88, height * 0.96, 46 * bf, 0, Math.PI * 2);
      ctx.fill();
    }
    if (p < 0.38) {
      const rt = p / 0.38;
      const rx = lerp(mz[0], fx.tx, rt);
      const ry = lerp(mz[1], fx.ty, rt);
      for (let s = 0; s < 7; s += 1) {
        const st = rt * (s / 7);
        const sx = lerp(mz[0], fx.tx, st);
        const sy = lerp(mz[1], fx.ty, st);
        ctx.fillStyle = nv ? "rgba(186, 230, 253, 0.35)" : "rgba(226, 232, 240, 0.38)";
        ctx.beginPath();
        ctx.arc(sx, sy, 4 + (1 - st) * 10, 0, Math.PI * 2);
        ctx.fill();
      }
      ctx.strokeStyle = nv ? "#7dd3fc" : "#fde047";
      ctx.lineWidth = 3.5;
      ctx.beginPath();
      ctx.moveTo(mz[0], mz[1]);
      ctx.lineTo(rx, ry);
      ctx.stroke();
      ctx.fillStyle = "#ffffff";
      ctx.beginPath();
      ctx.arc(rx, ry, 5, 0, Math.PI * 2);
      ctx.fill();
    }
    const r = p * Math.min(width, height) * 0.56;
    const g = ctx.createRadialGradient(fx.tx, fx.ty, r * 0.08, fx.tx, fx.ty, Math.max(8, r));
    if (g && typeof g.addColorStop === "function") {
      if (nv) {
        g.addColorStop(0, `rgba(224, 242, 254, ${0.85 * (1 - p)})`);
        g.addColorStop(0.5, `rgba(56, 189, 248, ${0.65 * (1 - p)})`);
        g.addColorStop(1, "rgba(14, 165, 233, 0)");
      } else {
        g.addColorStop(0, `rgba(255, 251, 235, ${0.92 * (1 - p)})`);
        g.addColorStop(0.45, `rgba(249, 115, 22, ${0.72 * (1 - p)})`);
        g.addColorStop(1, "rgba(239, 68, 68, 0)");
      }
      ctx.fillStyle = g;
    } else {
      ctx.fillStyle = nv ? "#38bdf8" : "#f97316";
    }
    ctx.beginPath();
    ctx.arc(fx.tx, fx.ty, Math.max(8, r), 0, Math.PI * 2);
    ctx.fill();
  } else {
    if (p < 0.24) {
      const mb = 1 - p / 0.24;
      ctx.fillStyle = nv ? `rgba(103, 232, 249, ${mb * 0.8})` : `rgba(254, 240, 138, ${mb * 0.88})`;
      ctx.beginPath();
      ctx.ellipse(mz[0] - 8, mz[1] - 6, 34 * mb, 14 * mb, 0.45, 0, Math.PI * 2);
      ctx.fill();
      ctx.strokeStyle = "#ffffff";
      ctx.lineWidth = 4.5 * mb;
      ctx.beginPath();
      ctx.moveTo(mz[0], mz[1]);
      ctx.lineTo(fx.tx, fx.ty);
      ctx.stroke();
    }
    const r = p * Math.min(width, height) * 0.60;
    ctx.strokeStyle = nv ? `rgba(103, 232, 249, ${1 - p})` : `rgba(250, 204, 21, ${1 - p})`;
    ctx.lineWidth = 5 * (1 - p) + 1;
    ctx.beginPath();
    ctx.arc(fx.tx, fx.ty, Math.max(6, r), 0, Math.PI * 2);
    ctx.stroke();
    ctx.strokeStyle = nv ? `rgba(56, 189, 248, ${(1 - p) * 0.7})` : `rgba(249, 115, 22, ${(1 - p) * 0.7})`;
    ctx.lineWidth = 2.5 * (1 - p) + 0.5;
    ctx.beginPath();
    ctx.arc(fx.tx, fx.ty, Math.max(4, r * 0.58), 0, Math.PI * 2);
    ctx.stroke();
  }
  ctx.restore();
}

function drawFloatingTexts(ctx, state) {
  if (!state.floatingTexts.length) return;
  ctx.save();
  ctx.font = "700 10.5px system-ui, sans-serif";
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  for (const ft of state.floatingTexts) {
    const a = clamp(1 - ft.age / ft.life, 0, 1);
    const rise = ft.age * 36;
    const tw = ctx.measureText(ft.text).width + 14;
    const fx = ft.x;
    const fy = ft.y - 16 - rise;
    ctx.globalAlpha = a;
    ctx.fillStyle = "rgba(6, 12, 24, 0.88)";
    ctx.strokeStyle = ft.color;
    ctx.lineWidth = 1.2;
    roundedRectPath(ctx, fx - tw / 2, fy - 10, tw, 20, 10);
    ctx.fill();
    ctx.stroke();
    ctx.fillStyle = ft.color;
    ctx.fillText(ft.text, fx, fy);
  }
  ctx.restore();
}

function formatTargetCalloutTitle(target, sep = " — ") {
  const shortLabel = String((target && (target.short_label ?? target.target_id)) || "").trim();
  const fullName = String((target && (target.full_name ?? target.label)) || "").trim();
  if (!shortLabel) return fullName;
  if (!fullName || shortLabel.toLowerCase() === fullName.toLowerCase()) return shortLabel;
  return `${shortLabel}${sep}${fullName}`;
}

function drawReticleAndTooltip(ctx, state, width, height) {
  const cx = state.cursorX;
  const cy = state.cursorY;

  if (!state.scoped) {
    ctx.save();
    const hoverCol = state.hoveredTarget ? "#38bdf8" : "rgba(226, 232, 240, 0.72)";
    ctx.strokeStyle = hoverCol;
    ctx.lineWidth = 1.6;
    const gap = state.hoveredTarget ? 5 : 7;
    const arm = 12;
    ctx.beginPath();
    ctx.moveTo(cx - arm, cy);
    ctx.lineTo(cx - gap, cy);
    ctx.moveTo(cx + gap, cy);
    ctx.lineTo(cx + arm, cy);
    ctx.moveTo(cx, cy - arm);
    ctx.lineTo(cx, cy - gap);
    ctx.moveTo(cx, cy + gap);
    ctx.lineTo(cx, cy + arm);
    ctx.stroke();
    ctx.fillStyle = hoverCol;
    ctx.beginPath();
    ctx.arc(cx, cy, 1.8, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  if (state.hitMarker.age < 0.24) {
    const a = 1 - state.hitMarker.age / 0.24;
    ctx.save();
    ctx.strokeStyle = state.hitMarker.color;
    ctx.globalAlpha = a;
    ctx.lineWidth = 2.4;
    const x = state.hitMarker.x;
    const y = state.hitMarker.y;
    const s = 11 + state.hitMarker.age * 24;
    ctx.beginPath();
    ctx.moveTo(x - s, y - s);
    ctx.lineTo(x - 4, y - 4);
    ctx.moveTo(x + s, y - s);
    ctx.lineTo(x + 4, y - 4);
    ctx.moveTo(x - s, y + s);
    ctx.lineTo(x - 4, y + 4);
    ctx.moveTo(x + s, y + s);
    ctx.lineTo(x + 4, y + 4);
    ctx.stroke();
    ctx.restore();
  }

  drawFloatingTexts(ctx, state);

  if (state.hoveredTarget && !state.scoped) {
    const t = state.hoveredTarget;
    const rating = state.ratingsMap[t.target_id];
    const line1 = formatTargetCalloutTitle(t, " — ");
    const metaParts = [];
    if (t.lobe) metaParts.push(t.lobe.toUpperCase());
    if (t.cluster) metaParts.push(t.cluster.toUpperCase());
    if (t.hint) metaParts.push(t.hint);
    metaParts.push(rating ? `FLAGGED: ${rating}` : "INTACT (PASS)");
    const line2 = metaParts.join(" · ");

    ctx.save();
    ctx.font = "700 11px system-ui, sans-serif";
    const w1 = ctx.measureText(line1).width;
    ctx.font = "600 10px system-ui, sans-serif";
    const w2 = ctx.measureText(line2).width;
    const boxW = Math.min(width - 20, Math.max(w1, w2) + 18);
    const boxH = 38;
    const tx = clamp(cx + 16, 8, width - boxW - 8);
    const ty = clamp(cy - boxH - 12, 8, height - boxH - 28);

    ctx.fillStyle = "rgba(8, 14, 28, 0.92)";
    ctx.strokeStyle = rating === "FAIL" ? "#ef4444" : rating === "UNCERTAIN" ? "#f59e0b" : "#38bdf8";
    ctx.lineWidth = 1.3;
    roundedRectPath(ctx, tx, ty, boxW, boxH, 7);
    ctx.fill();
    ctx.stroke();

    ctx.fillStyle = "#f8fafc";
    ctx.font = "700 11px system-ui, sans-serif";
    ctx.fillText(line1, tx + 9, ty + 15);
    ctx.fillStyle = rating === "FAIL" ? "#fca5a5" : rating === "UNCERTAIN" ? "#fcd34d" : "#7dd3fc";
    ctx.font = "600 10px system-ui, sans-serif";
    ctx.fillText(line2, tx + 9, ty + 30);
    ctx.restore();
  }
}
"""

__all__ = ["WEAPONS_HUD_JS"]
