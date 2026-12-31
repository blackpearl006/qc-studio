"""True 3D down-the-barrel PBR CS2/PUBG weapon viewmodels, ADS optics, AWP ballistic scope & minimal HUD."""

from __future__ import annotations

WEAPONS_HUD_JS = """\
// ---------- Real 3D Down-the-Barrel PBR Foreground Weapon Viewmodels (Three.js sceneVM) ----------
function createThreeViewmodelSystem(THREE) {
  const sceneVM = new THREE.Scene();
  const cameraVM = new THREE.PerspectiveCamera(48, 1.0, 0.015, 8.0);

  // Crisp 3-point tactical weapon lighting + dynamic muzzle-flash light
  const vmAmb = new THREE.HemisphereLight(0xdce7ff, 0x161c28, 0.95);
  sceneVM.add(vmAmb);

  const vmKey = new THREE.DirectionalLight(0xffffff, 1.65);
  vmKey.position.set(1.2, 1.8, 1.6);
  sceneVM.add(vmKey);

  const vmRim = new THREE.DirectionalLight(0x88bfff, 1.05);
  vmRim.position.set(-1.6, 0.9, -1.2);
  sceneVM.add(vmRim);

  const vmMuzzleLight = new THREE.PointLight(0xffb454, 0.0, 3.5, 1.6);
  vmMuzzleLight.position.set(0.0, 0.0, -0.72);
  sceneVM.add(vmMuzzleLight);

  // Shared PBR Materials
  const mats = {
    gunmetal: new THREE.MeshStandardMaterial({ color: 0x2d3542, metalness: 0.88, roughness: 0.22 }),
    darkSteel: new THREE.MeshStandardMaterial({ color: 0x1b212b, metalness: 0.84, roughness: 0.30 }),
    chrome: new THREE.MeshStandardMaterial({ color: 0xcbd5e1, metalness: 0.94, roughness: 0.16 }),
    polymer: new THREE.MeshStandardMaterial({ color: 0x171b22, metalness: 0.14, roughness: 0.72 }),
    oliveChassis: new THREE.MeshStandardMaterial({ color: 0x2e3b31, metalness: 0.22, roughness: 0.62 }),
    walnut: new THREE.MeshStandardMaterial({ color: 0x7a421d, metalness: 0.06, roughness: 0.50 }),
    gloveDark: new THREE.MeshStandardMaterial({ color: 0x1d232d, metalness: 0.08, roughness: 0.78 }),
    gloveKnuckle: new THREE.MeshStandardMaterial({ color: 0x333c4b, metalness: 0.24, roughness: 0.58 }),
    tritium: new THREE.MeshBasicMaterial({ color: 0x34f599 }),
    holoRed: new THREE.MeshBasicMaterial({ color: 0xff2d38, transparent: true, opacity: 0.95, side: THREE.DoubleSide }),
    holoCyan: new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.95, side: THREE.DoubleSide }),
    opticGlass: new THREE.MeshPhysicalMaterial({
      color: 0x1d3a4f,
      transparent: true,
      opacity: 0.26,
      roughness: 0.06,
      metalness: 0.1,
      side: THREE.DoubleSide,
    }),
    lensReflect: new THREE.MeshPhysicalMaterial({
      color: 0x10b981,
      metalness: 0.7,
      roughness: 0.1,
      clearcoat: 1.0,
    }),
    warheadRed: new THREE.MeshStandardMaterial({ color: 0xb91c1c, metalness: 0.45, roughness: 0.36 }),
    // Non-violent clinical PBR skins
    nvWhite: new THREE.MeshStandardMaterial({ color: 0xdbe4f0, metalness: 0.42, roughness: 0.26 }),
    nvAmber: new THREE.MeshStandardMaterial({ color: 0xf59e0b, metalness: 0.55, roughness: 0.26 }),
    nvCrimson: new THREE.MeshStandardMaterial({ color: 0xe11d48, metalness: 0.55, roughness: 0.28 }),
    nvCyan: new THREE.MeshStandardMaterial({ color: 0x0ea5e9, metalness: 0.55, roughness: 0.24 }),
    nvGlove: new THREE.MeshStandardMaterial({ color: 0x1e3a5f, metalness: 0.10, roughness: 0.65 }),
  };

  function addBox(parent, w, h, d, mat, x, y, z) {
    const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), mat);
    m.position.set(x, y, z);
    parent.add(m);
    return m;
  }

  function addCyl(parent, rt, rb, len, segs, mat, x, y, z, rotX = Math.PI / 2) {
    const m = new THREE.Mesh(new THREE.CylinderGeometry(rt, rb, len, segs), mat);
    m.rotation.x = rotX;
    m.position.set(x, y, z);
    parent.add(m);
    return m;
  }

  function buildGlovedHand(side, nv) {
    const g = new THREE.Group();
    const gMat = nv ? mats.nvGlove : mats.gloveDark;
    const kMat = nv ? mats.nvCyan : mats.gloveKnuckle;
    // Forearm sleeve
    const arm = addBox(g, 0.068, 0.064, 0.22, gMat, side * 0.015, -0.055, 0.14);
    arm.rotation.x = 0.24;
    arm.rotation.y = -side * 0.16;
    // Palm & tactical knuckle guard
    addBox(g, 0.058, 0.054, 0.088, gMat, 0, -0.015, 0.0);
    addBox(g, 0.060, 0.016, 0.052, kMat, 0, 0.014, -0.012);
    // Wrapped fingers + thumb
    for (let f = 0; f < 3; f += 1) {
      addBox(g, 0.016, 0.036, 0.022, gMat, -side * 0.022, -0.018, -0.028 - f * 0.018);
    }
    const thumb = addBox(g, 0.018, 0.020, 0.052, gMat, -side * 0.030, 0.016, -0.016);
    thumb.rotation.x = -0.25;
    return g;
  }

  function buildMuzzleFlashMesh(nv) {
    const flash = new THREE.Group();
    const fMat = new THREE.MeshBasicMaterial({
      color: nv ? 0x7dd3fc : 0xfff0a8,
      transparent: true,
      opacity: 0.92,
      side: THREE.DoubleSide,
    });
    const coreMat = new THREE.MeshBasicMaterial({
      color: nv ? 0x38bdf8 : 0xf97316,
      transparent: true,
      opacity: 0.78,
      side: THREE.DoubleSide,
    });
    for (let a = 0; a < 3; a += 1) {
      const plane = new THREE.Mesh(new THREE.PlaneGeometry(0.16, 0.055), a === 0 ? fMat : coreMat);
      plane.rotation.z = (a * Math.PI) / 3;
      flash.add(plane);
    }
    const cone = new THREE.Mesh(new THREE.ConeGeometry(0.048, 0.22, 8), coreMat);
    cone.rotation.x = -Math.PI / 2;
    cone.position.z = -0.10;
    flash.add(cone);
    flash.visible = false;
    return flash;
  }

  // Build down-the-barrel 3D weapon rig (always pointing along -Z!)
  function buildWeaponModel(key, nv) {
    const root = new THREE.Group();
    let slideGroup = null;
    let boltGroup = null;
    let hipPos = new THREE.Vector3(0.20, -0.20, -0.44);
    let adsPos = new THREE.Vector3(0.0, -0.068, -0.34);
    let muzzleLocal = new THREE.Vector3(0.0, 0.036, -0.46);

    const bodyMetal = nv ? mats.nvWhite : mats.gunmetal;
    const frameMat = nv ? mats.nvWhite : mats.polymer;

    if (key === "pistol") {
      // USP-S / Glock Tactical Pistol looking straight down the tritium iron sights
      addBox(root, 0.044, 0.034, 0.24, frameMat, 0, -0.008, -0.04);
      const grip = addBox(root, 0.040, 0.115, 0.062, frameMat, 0, -0.072, 0.055);
      grip.rotation.x = -0.22;
      addBox(root, 0.012, 0.032, 0.042, frameMat, 0, -0.036, -0.005); // trigger guard

      slideGroup = new THREE.Group();
      root.add(slideGroup);
      addBox(slideGroup, 0.046, 0.040, 0.25, nv ? mats.nvAmber : mats.gunmetal, 0, 0.026, -0.042);
      // Slide serrations & ejection port recess
      addBox(slideGroup, 0.048, 0.014, 0.046, mats.darkSteel, 0.004, 0.036, -0.035);
      // Glowing 3-dot green tritium iron sights (rear notch + front post)
      const rearL = addBox(slideGroup, 0.011, 0.013, 0.012, mats.darkSteel, -0.014, 0.052, 0.068);
      const rearR = addBox(slideGroup, 0.011, 0.013, 0.012, mats.darkSteel, 0.014, 0.052, 0.068);
      const frontP = addBox(slideGroup, 0.006, 0.014, 0.012, mats.darkSteel, 0.0, 0.052, -0.155);
      const dotMat = nv ? mats.holoCyan : mats.tritium;
      addBox(rearL, 0.0045, 0.0045, 0.003, dotMat, 0, 0.001, 0.006);
      addBox(rearR, 0.0045, 0.0045, 0.003, dotMat, 0, 0.001, 0.006);
      addBox(frontP, 0.0045, 0.0045, 0.003, dotMat, 0, 0.001, 0.006);

      // Tactical suppressor barrel
      addCyl(root, 0.016, 0.016, 0.19, 14, nv ? mats.nvWhite : mats.darkSteel, 0, 0.026, -0.255);
      addCyl(root, 0.009, 0.009, 0.01, 10, mats.polymer, 0, 0.026, -0.352);

      // Dual gloved hands supporting pistol grip
      const rHand = buildGlovedHand(1, nv);
      rHand.position.set(0.012, -0.072, 0.065);
      const lHand = buildGlovedHand(-1, nv);
      lHand.position.set(-0.024, -0.082, 0.042);
      lHand.rotation.y = 0.28;
      root.add(rHand, lHand);

      hipPos.set(0.19, -0.19, -0.43);
      adsPos.set(0.0, -0.053, -0.31);
      muzzleLocal.set(0.0, 0.026, -0.37);
    } else if (key === "m15") {
      // M4A1-S Tactical Carbine with illuminated EOTech holographic sight!
      addBox(root, 0.058, 0.066, 0.26, bodyMetal, 0, 0.0, 0.0); // upper/lower receiver
      addBox(root, 0.064, 0.012, 0.26, mats.darkSteel, 0, 0.038, -0.01); // Picatinny top rail
      addBox(root, 0.056, 0.058, 0.28, nv ? mats.nvCrimson : mats.darkSteel, 0, 0.006, -0.27); // quad-rail handguard
      // Rail vent slots
      for (let v = 0; v < 4; v += 1) {
        addBox(root, 0.060, 0.012, 0.026, mats.polymer, 0, 0.006, -0.17 - v * 0.055);
      }
      // Silenced M4A1-S barrel
      addCyl(root, 0.018, 0.018, 0.26, 14, nv ? mats.nvWhite : mats.darkSteel, 0, 0.008, -0.53);
      // Curved magazine + pistol grip + stock buffer
      const mag = addBox(root, 0.034, 0.14, 0.066, mats.polymer, 0, -0.095, -0.08);
      mag.rotation.x = 0.16;
      const grip = addBox(root, 0.038, 0.10, 0.052, mats.polymer, 0, -0.075, 0.08);
      grip.rotation.x = -0.26;
      addCyl(root, 0.024, 0.026, 0.18, 12, mats.polymer, 0, 0.005, 0.22);

      // Reciprocating bolt carrier visible in right ejection port
      boltGroup = new THREE.Group();
      addBox(boltGroup, 0.012, 0.022, 0.075, mats.chrome, 0.028, 0.012, -0.02);
      root.add(boltGroup);

      // Illuminated EOTech Holographic Sight (anodized hood + clear tinted glass + floating crimson reticle!)
      const eotech = new THREE.Group();
      eotech.position.set(0, 0.068, -0.015);
      root.add(eotech);
      addBox(eotech, 0.054, 0.016, 0.082, mats.darkSteel, 0, -0.020, 0); // mount base
      addBox(eotech, 0.009, 0.052, 0.062, mats.gunmetal, -0.026, 0.012, 0); // left hood wall
      addBox(eotech, 0.009, 0.052, 0.062, mats.gunmetal, 0.026, 0.012, 0); // right hood wall
      addBox(eotech, 0.060, 0.009, 0.062, mats.gunmetal, 0, 0.038, 0); // top hood bridge
      const glassPane = new THREE.Mesh(new THREE.PlaneGeometry(0.044, 0.042), mats.opticGlass);
      glassPane.position.set(0, 0.012, -0.006);
      eotech.add(glassPane);
      const reticleMat = nv ? mats.holoCyan : mats.holoRed;
      const holoRing = new THREE.Mesh(new THREE.RingGeometry(0.0085, 0.0102, 24), reticleMat);
      holoRing.position.set(0, 0.012, -0.005);
      const holoDot = new THREE.Mesh(new THREE.CircleGeometry(0.0020, 12), reticleMat);
      holoDot.position.set(0, 0.012, -0.004);
      eotech.add(holoRing, holoDot);

      // Gloved hands (right grip, left handguard)
      const rHand = buildGlovedHand(1, nv);
      rHand.position.set(0.018, -0.075, 0.095);
      const lHand = buildGlovedHand(-1, nv);
      lHand.position.set(-0.026, -0.042, -0.26);
      lHand.rotation.y = 0.22;
      root.add(rHand, lHand);

      hipPos.set(0.21, -0.21, -0.47);
      adsPos.set(0.0, -0.080, -0.25);
      muzzleLocal.set(0.0, 0.008, -0.68);
    } else if (key === "ak47") {
      // AK-47 with stamped steel receiver, oiled walnut wood furniture & steel iron sights!
      addBox(root, 0.056, 0.068, 0.26, mats.darkSteel, 0, 0.0, 0.0); // stamped receiver
      addBox(root, 0.050, 0.022, 0.24, mats.gunmetal, 0, 0.036, 0.005); // ribbed dust cover
      // Oiled walnut wood stock + lower & upper handguard!
      const stock = addBox(root, 0.046, 0.078, 0.22, mats.walnut, 0, -0.016, 0.23);
      stock.rotation.x = -0.10;
      addBox(root, 0.054, 0.046, 0.22, mats.walnut, 0, -0.006, -0.24);
      addCyl(root, 0.022, 0.022, 0.19, 12, mats.walnut, 0, 0.028, -0.23);
      // Gas tube + barrel + slant compensator
      addCyl(root, 0.012, 0.012, 0.12, 10, mats.darkSteel, 0, 0.028, -0.37);
      addCyl(root, 0.012, 0.013, 0.30, 12, mats.gunmetal, 0, 0.002, -0.49);
      addCyl(root, 0.016, 0.014, 0.055, 10, mats.chrome, 0, 0.002, -0.65);
      // Iconic curved steel banana magazine
      const mag1 = addBox(root, 0.034, 0.11, 0.068, mats.darkSteel, 0, -0.085, -0.09);
      mag1.rotation.x = 0.22;
      const mag2 = addBox(root, 0.034, 0.095, 0.064, mats.darkSteel, 0, -0.165, -0.12);
      mag2.rotation.x = 0.44;
      const grip = addBox(root, 0.036, 0.095, 0.050, mats.walnut, 0, -0.072, 0.085);
      grip.rotation.x = -0.26;

      // Reciprocating chrome charging handle
      boltGroup = new THREE.Group();
      addBox(boltGroup, 0.038, 0.014, 0.048, mats.chrome, 0.032, 0.024, -0.04);
      root.add(boltGroup);

      // Rear tangent iron sight notch + hooded front sight post
      addBox(root, 0.014, 0.014, 0.032, mats.darkSteel, -0.012, 0.054, -0.095);
      addBox(root, 0.014, 0.014, 0.032, mats.darkSteel, 0.012, 0.054, -0.095);
      addBox(root, 0.005, 0.036, 0.014, mats.darkSteel, 0.0, 0.034, -0.59);
      const frontRing = new THREE.Mesh(new THREE.TorusGeometry(0.016, 0.0035, 8, 16), mats.darkSteel);
      frontRing.position.set(0, 0.048, -0.59);
      root.add(frontRing);
      addBox(root, 0.004, 0.012, 0.004, mats.tritium, 0, 0.048, -0.59);

      const rHand = buildGlovedHand(1, nv);
      rHand.position.set(0.018, -0.072, 0.10);
      const lHand = buildGlovedHand(-1, nv);
      lHand.position.set(-0.026, -0.044, -0.24);
      lHand.rotation.y = 0.20;
      root.add(rHand, lHand);

      hipPos.set(0.21, -0.21, -0.47);
      adsPos.set(0.0, -0.052, -0.27);
      muzzleLocal.set(0.0, 0.002, -0.69);
    } else if (key === "sniper") {
      // AWP / M24 Precision Bolt-Action Sniper Rifle
      addBox(root, 0.062, 0.074, 0.36, nv ? mats.nvCyan : mats.oliveChassis, 0, -0.006, -0.06);
      addBox(root, 0.052, 0.046, 0.28, mats.darkSteel, 0, 0.026, -0.04);
      // Heavy free-float fluted steel barrel + radial muzzle brake
      addCyl(root, 0.015, 0.019, 0.56, 14, mats.gunmetal, 0, 0.028, -0.48);
      addBox(root, 0.036, 0.030, 0.075, mats.darkSteel, 0, 0.028, -0.78);
      // Articulated chrome bolt handle
      boltGroup = new THREE.Group();
      boltGroup.position.set(0.028, 0.026, 0.04);
      addBox(boltGroup, 0.042, 0.010, 0.014, mats.chrome, 0.020, 0, 0);
      const knob = new THREE.Mesh(new THREE.SphereGeometry(0.012, 10, 8), mats.chrome);
      knob.position.set(0.044, -0.004, 0);
      boltGroup.add(knob);
      root.add(boltGroup);
      // Mounted variable ballistic optic scope
      addBox(root, 0.018, 0.028, 0.022, mats.darkSteel, 0, 0.058, -0.14);
      addBox(root, 0.018, 0.028, 0.022, mats.darkSteel, 0, 0.058, 0.02);
      addCyl(root, 0.022, 0.022, 0.28, 16, mats.darkSteel, 0, 0.084, -0.07);
      addCyl(root, 0.032, 0.023, 0.09, 16, mats.gunmetal, 0, 0.084, -0.24);
      addCyl(root, 0.026, 0.023, 0.07, 16, mats.gunmetal, 0, 0.084, 0.09);
      const lens = new THREE.Mesh(new THREE.CircleGeometry(0.023, 16), mats.lensReflect);
      lens.position.set(0, 0.084, 0.126);
      root.add(lens);
      // Folded bipod legs
      addCyl(root, 0.007, 0.007, 0.18, 8, mats.darkSteel, -0.036, -0.034, -0.34);
      addCyl(root, 0.007, 0.007, 0.18, 8, mats.darkSteel, 0.036, -0.034, -0.34);

      const rHand = buildGlovedHand(1, nv);
      rHand.position.set(0.020, -0.072, 0.11);
      const lHand = buildGlovedHand(-1, nv);
      lHand.position.set(-0.026, -0.048, -0.22);
      root.add(rHand, lHand);

      hipPos.set(0.22, -0.21, -0.49);
      adsPos.set(0.0, -0.084, -0.22);
      muzzleLocal.set(0.0, 0.028, -0.82);
    } else if (key === "bazooka") {
      // RPG-7 Shoulder Launcher looking down the tube + protruding warhead!
      addCyl(root, 0.044, 0.044, 0.72, 16, nv ? mats.nvCyan : mats.oliveChassis, 0, 0.02, -0.14);
      addCyl(root, 0.052, 0.052, 0.24, 14, nv ? mats.nvWhite : mats.walnut, 0, 0.02, -0.08); // heat shield
      // Protruding tandem warhead nose
      addCyl(root, 0.058, 0.038, 0.12, 14, nv ? mats.nvCyan : mats.warheadRed, 0, 0.02, -0.54);
      const cone = new THREE.Mesh(new THREE.ConeGeometry(0.058, 0.15, 14), nv ? mats.nvWhite : mats.warheadRed);
      cone.rotation.x = -Math.PI / 2;
      cone.position.set(0, 0.02, -0.67);
      root.add(cone);
      // Iron ladder sight
      addBox(root, 0.008, 0.075, 0.008, mats.darkSteel, -0.035, 0.085, -0.34);
      addBox(root, 0.008, 0.075, 0.008, mats.darkSteel, 0.035, 0.085, -0.34);
      addBox(root, 0.072, 0.006, 0.008, mats.tritium, 0, 0.105, -0.34);

      const rHand = buildGlovedHand(1, nv);
      rHand.position.set(0.024, -0.068, -0.05);
      const lHand = buildGlovedHand(-1, nv);
      lHand.position.set(-0.028, -0.065, -0.24);
      root.add(rHand, lHand);

      hipPos.set(0.24, -0.18, -0.45);
      adsPos.set(0.04, -0.10, -0.36);
      muzzleLocal.set(0.0, 0.02, -0.76);
    } else if (key === "tank" || key === "torpedo") {
      // Heavy Cannon / Hydro-Torpedo Launch Tube
      const tubeMat = key === "torpedo" ? mats.nvCyan : nv ? mats.nvWhite : mats.gunmetal;
      addBox(root, 0.12, 0.10, 0.34, mats.darkSteel, 0, -0.01, -0.02);
      addCyl(root, 0.046, 0.054, 0.56, 16, tubeMat, 0, 0.015, -0.38);
      for (let r = 0; r < 3; r += 1) {
        const coil = new THREE.Mesh(
          new THREE.TorusGeometry(0.054, 0.008, 8, 18),
          key === "torpedo" ? mats.holoCyan : mats.nvAmber
        );
        coil.position.set(0, 0.015, -0.24 - r * 0.14);
        root.add(coil);
      }
      const rHand = buildGlovedHand(1, nv);
      rHand.position.set(0.036, -0.082, 0.04);
      root.add(rHand);
      hipPos.set(0.24, -0.20, -0.48);
      adsPos.set(0.06, -0.12, -0.38);
      muzzleLocal.set(0.0, 0.015, -0.70);
    } else {
      // F-35 Tactical Laser Target Designator (binocular laser optics + glowing targeting screen!)
      addBox(root, 0.14, 0.088, 0.16, mats.darkSteel, 0, 0.0, -0.08);
      addCyl(root, 0.026, 0.028, 0.10, 14, mats.gunmetal, -0.034, 0.016, -0.18);
      addCyl(root, 0.026, 0.028, 0.10, 14, mats.gunmetal, 0.034, 0.016, -0.18);
      const emitDot = new THREE.Mesh(new THREE.CircleGeometry(0.016, 14), nv ? mats.holoCyan : mats.holoRed);
      emitDot.position.set(0.034, 0.016, -0.232);
      emitDot.rotation.y = Math.PI;
      root.add(emitDot);
      // Glowing rear targeting display
      const screen = new THREE.Mesh(
        new THREE.PlaneGeometry(0.10, 0.056),
        new THREE.MeshBasicMaterial({ color: nv ? 0x0ea5e9 : 0xec4899, transparent: true, opacity: 0.72 })
      );
      screen.position.set(0, 0.002, 0.002);
      root.add(screen);
      const rHand = buildGlovedHand(1, nv);
      rHand.position.set(0.068, -0.052, -0.04);
      const lHand = buildGlovedHand(-1, nv);
      lHand.position.set(-0.068, -0.052, -0.04);
      root.add(rHand, lHand);

      hipPos.set(0.18, -0.18, -0.40);
      adsPos.set(0.0, -0.06, -0.32);
      muzzleLocal.set(0.034, 0.016, -0.25);
    }

    const muzzleFlash = buildMuzzleFlashMesh(nv);
    muzzleFlash.position.copy(muzzleLocal);
    root.add(muzzleFlash);

    return { root, slideGroup, boltGroup, muzzleFlash, hipPos, adsPos, muzzleLocal };
  }

  const rigCache = new Map();
  let activeRigKey = "";
  let activeRig = null;
  let swayX = 0;
  let swayY = 0;

  function ensureRig(state) {
    const nv = state.policy === "non_violent";
    const modelId = state.equippedWeaponId === "rifle" ? (state.rifleVariant === "ak47" && !nv ? "ak47" : "m15") : state.equippedWeaponId;
    const cacheKey = `${modelId}:${nv ? "nv" : "std"}`;
    if (cacheKey === activeRigKey && activeRig) return activeRig;
    if (activeRig) sceneVM.remove(activeRig.root);
    let rig = rigCache.get(cacheKey);
    if (!rig) {
      rig = buildWeaponModel(modelId, nv);
      rigCache.set(cacheKey, rig);
    }
    sceneVM.add(rig.root);
    activeRigKey = cacheKey;
    activeRig = rig;
    return rig;
  }

  function update(dt, state, aspect) {
    if (Math.abs(cameraVM.aspect - aspect) > 0.002) {
      cameraVM.aspect = aspect;
      cameraVM.updateProjectionMatrix();
    }
    const rig = ensureRig(state);
    const ads = clamp(state.adsBlend || 0, 0, 1);

    // Smooth weapon inertia sway from mouse movement + subtle breathing bob
    swayX = lerp(swayX, clamp(-(state.lookVelX || 0) * 0.032, -0.038, 0.038), clamp(dt * 10, 0, 1));
    swayY = lerp(swayY, clamp(-(state.lookVelY || 0) * 0.028, -0.032, 0.032), clamp(dt * 10, 0, 1));
    const bobAmp = state.reducedMotion ? 0 : (1.0 - ads * 0.85) * 0.0045;
    const bobX = Math.sin(state.timeSec * 1.9) * bobAmp;
    const bobY = Math.cos(state.timeSec * 3.8) * bobAmp * 0.65;

    // Punchy CS2 recoil kickback & muzzle climb
    const rec = state.recoil || 0;
    const kickZ = rec * (state.equippedWeaponId === "sniper" ? 0.09 : state.equippedWeaponId === "pistol" ? 0.042 : 0.062);
    const kickPitch = rec * (state.equippedWeaponId === "pistol" ? 0.14 : 0.10);

    rig.root.position.lerpVectors(rig.hipPos, rig.adsPos, ads);
    rig.root.position.x += swayX * (1.0 - ads * 0.72) + bobX;
    rig.root.position.y += swayY * (1.0 - ads * 0.72) + bobY - rec * 0.012;
    rig.root.position.z += kickZ;

    rig.root.rotation.x = kickPitch + swayY * 0.85;
    rig.root.rotation.y = lerp(0.055, 0.0, ads) + swayX * 0.95;
    rig.root.rotation.z = swayX * -0.45;

    // Reciprocating pistol slide & rifle/sniper bolt cycle
    if (rig.slideGroup) {
      rig.slideGroup.position.z = rec * 0.048;
    }
    if (rig.boltGroup) {
      if (state.equippedWeaponId === "sniper") {
        const boltPhase = clamp(rec * 1.3, 0, 1);
        rig.boltGroup.rotation.z = boltPhase * 0.82;
        rig.boltGroup.position.z = 0.04 + boltPhase * 0.055;
      } else {
        rig.boltGroup.position.z = rec * 0.044;
      }
    }

    // 3D muzzle flash star & foreground flash light
    const flashOn = state.muzzleFlash > 0.22;
    rig.muzzleFlash.visible = flashOn;
    if (flashOn) {
      rig.muzzleFlash.rotation.z = state.timeSec * 42.0;
      const fs = 0.75 + state.muzzleFlash * 0.65;
      rig.muzzleFlash.scale.setScalar(fs);
    }
    vmMuzzleLight.intensity = state.muzzleFlash * 10.0;
    vmMuzzleLight.color.setHex(state.policy === "non_violent" ? 0x38bdf8 : 0xffbe64);
  }

  function getMuzzleOffsetLocal() {
    if (!activeRig) return new THREE.Vector3(0.18, -0.14, -0.82);
    return activeRig.root.position.clone().add(activeRig.muzzleLocal);
  }

  function dispose() {
    rigCache.clear();
    activeRig = null;
  }

  return { sceneVM, cameraVM, update, getMuzzleOffsetLocal, dispose };
}

// ---------- Target Callout Formatting & Minimal Tactical 2D HUD / Ballistic Sniper Scope ----------
function formatTargetCalloutTitle(target, sep = " · ") {
  const shortLabel = String((target && (target.short_label ?? target.target_id)) || "").trim();
  const fullName = String((target && (target.full_name ?? target.label)) || "").trim();
  if (!shortLabel) return fullName;
  if (!fullName || shortLabel.toLowerCase() === fullName.toLowerCase()) return shortLabel;
  return `${shortLabel}${sep}${fullName}`;
}

function drawFallbackDownBarrelWeapon2D(ctx, state, width, height) {
  if (state.equippedWeaponId === "sniper" && state.adsBlend > 0.65) return;
  const ads = clamp(state.adsBlend || 0, 0, 1);
  const cx = lerp(width * 0.64, width * 0.50, ads);
  const cy = lerp(height * 0.86, height * 0.66, ads) + state.recoil * 18;
  const nv = state.policy === "non_violent";
  ctx.save();
  ctx.translate(cx, cy);
  ctx.fillStyle = nv ? "#cbd5e1" : "#252d3a";
  ctx.strokeStyle = "rgba(255,255,255,0.22)";
  ctx.lineWidth = 1.4;
  // Clean perspective down-the-barrel silhouette
  ctx.beginPath();
  ctx.moveTo(-26, 56);
  ctx.lineTo(-12, -48);
  ctx.lineTo(12, -48);
  ctx.lineTo(26, 56);
  ctx.closePath();
  ctx.fill();
  ctx.stroke();

  // Sight element
  if (state.equippedWeaponId === "pistol") {
    ctx.fillStyle = nv ? "#38bdf8" : "#34f599";
    ctx.fillRect(-10, -42, 4, 4);
    ctx.fillRect(6, -42, 4, 4);
    ctx.fillRect(-2, -52, 4, 5);
  } else if (state.equippedWeaponId === "rifle") {
    ctx.strokeStyle = "#475569";
    ctx.lineWidth = 2.4;
    ctx.strokeRect(-14, -68, 28, 22);
    ctx.fillStyle = nv ? "#38bdf8" : "#ef4444";
    ctx.beginPath();
    ctx.arc(0, -57, 2.6, 0, Math.PI * 2);
    ctx.fill();
  }
  ctx.restore();
}

function drawBallisticSniperScope(ctx, state, width, height) {
  if (state.equippedWeaponId !== "sniper" || state.adsBlend < 0.65) return;
  const alpha = clamp((state.adsBlend - 0.65) / 0.35, 0, 1);
  const cx = width * 0.5;
  const cy = height * 0.5;
  const scopeR = Math.min(width, height) * 0.43;

  ctx.save();
  ctx.globalAlpha = alpha;

  // Deep matte black optical tube surround
  ctx.fillStyle = "#020408";
  ctx.beginPath();
  ctx.rect(0, 0, width, height);
  ctx.arc(cx, cy, scopeR, 0, Math.PI * 2, true);
  ctx.fill();

  // Subtle internal lens edge vignette
  const vig = ctx.createRadialGradient(cx, cy, scopeR * 0.70, cx, cy, scopeR);
  if (vig && typeof vig.addColorStop === "function") {
    vig.addColorStop(0, "rgba(0, 0, 0, 0)");
    vig.addColorStop(0.84, state.xrayActive ? "rgba(14, 165, 233, 0.08)" : "rgba(0, 0, 0, 0.16)");
    vig.addColorStop(1, "rgba(0, 0, 0, 0.84)");
    ctx.fillStyle = vig;
    ctx.beginPath();
    ctx.arc(cx, cy, scopeR, 0, Math.PI * 2);
    ctx.fill();
  }

  // Thick outer duplex posts + razor-fine mil-dot stadia lines
  ctx.save();
  ctx.beginPath();
  ctx.arc(cx, cy, scopeR, 0, Math.PI * 2);
  ctx.clip();

  ctx.strokeStyle = "rgba(12, 16, 22, 0.92)";
  ctx.lineWidth = 3.2;
  ctx.beginPath();
  ctx.moveTo(cx - scopeR, cy);
  ctx.lineTo(cx - scopeR * 0.44, cy);
  ctx.moveTo(cx + scopeR * 0.44, cy);
  ctx.lineTo(cx + scopeR, cy);
  ctx.moveTo(cx, cy + scopeR * 0.44);
  ctx.lineTo(cx, cy + scopeR);
  ctx.stroke();

  ctx.strokeStyle = "rgba(226, 232, 240, 0.78)";
  ctx.lineWidth = 1.0;
  ctx.beginPath();
  ctx.moveTo(cx - scopeR, cy);
  ctx.lineTo(cx + scopeR, cy);
  ctx.moveTo(cx, cy - scopeR);
  ctx.lineTo(cx, cy + scopeR);
  ctx.stroke();

  // Calibrated ballistic mil-dots & windage ticks
  const step = scopeR * 0.11;
  ctx.fillStyle = "#e2e8f0";
  for (let m = -3; m <= 3; m += 1) {
    if (m === 0) continue;
    ctx.beginPath();
    ctx.arc(cx + m * step, cy, 1.8, 0, Math.PI * 2);
    ctx.arc(cx, cy + m * step, 1.8, 0, Math.PI * 2);
    ctx.fill();
    // Stadia holdover bars below center
    if (m > 0) {
      const hw = 7 + m * 4;
      ctx.beginPath();
      ctx.moveTo(cx - hw, cy + m * step);
      ctx.lineTo(cx + hw, cy + m * step);
      ctx.stroke();
    }
  }

  // Illuminated center pinpoint dot
  ctx.fillStyle = state.policy === "non_violent" ? "#38bdf8" : "#ef4444";
  ctx.beginPath();
  ctx.arc(cx, cy, 2.2, 0, Math.PI * 2);
  ctx.fill();
  ctx.restore();

  // Machined bezel ring
  ctx.strokeStyle = "rgba(148, 163, 184, 0.35)";
  ctx.lineWidth = 2.0;
  ctx.beginPath();
  ctx.arc(cx, cy, scopeR, 0, Math.PI * 2);
  ctx.stroke();

  // Minimal ballistic telemetry inside upper/lower bevel
  const mag = (state.sniperZoom || 3.5).toFixed(1);
  const dist = state.hoveredDistance ? `${state.hoveredDistance.toFixed(1)}m` : "4.1m";
  const breathTag = state.holdBreath ? " · BREATH LOCKED" : " · [SHIFT] STEADY";
  const xrayTag = state.xrayActive ? " · X-RAY" : "";
  ctx.fillStyle = "rgba(226, 232, 240, 0.82)";
  ctx.font = "700 10px monospace";
  ctx.textAlign = "center";
  ctx.fillText(`OPTIC ${mag}× · RNG ${dist}${xrayTag}${breathTag}`, cx, Math.max(22, cy - scopeR - 10));
  ctx.restore();
}

function drawTacticalHudOverlay(ctx, state, width, height, useFallback2D) {
  ctx.clearRect(0, 0, width, height);

  if (useFallback2D) {
    drawFallbackDownBarrelWeapon2D(ctx, state, width, height);
  }

  const cx = width * 0.5;
  const cy = height * 0.5;
  const ads = clamp(state.adsBlend || 0, 0, 1);

  // Razor-thin CS2 dynamic center crosshair (smoothly vanishes into iron sights / EOTech / AWP scope)
  const crossAlpha = clamp(1.0 - ads * 1.45, 0, 1);
  if (crossAlpha > 0.02) {
    ctx.save();
    ctx.globalAlpha = crossAlpha;
    const isLockedTarget = Boolean(state.hoveredTarget || state.hoveredRangeAction);
    const col = state.hoveredRangeAction === "next"
      ? "#34d399"
      : state.hoveredRangeAction === "prev"
        ? "#facc15"
        : state.hoveredTarget
          ? "#7dd3fc"
          : "rgba(235, 242, 250, 0.86)";
    const spread = 4.5 + state.recoil * 13.0 + (isLockedTarget ? -1.2 : 0);
    const arm = 7.5;

    ctx.strokeStyle = "rgba(0, 0, 0, 0.65)";
    ctx.lineWidth = 3.0;
    ctx.beginPath();
    ctx.moveTo(cx - spread - arm, cy);
    ctx.lineTo(cx - spread, cy);
    ctx.moveTo(cx + spread, cy);
    ctx.lineTo(cx + spread + arm, cy);
    ctx.moveTo(cx, cy - spread - arm);
    ctx.lineTo(cx, cy - spread);
    ctx.moveTo(cx, cy + spread);
    ctx.lineTo(cx, cy + spread + arm);
    ctx.stroke();

    ctx.strokeStyle = col;
    ctx.lineWidth = 1.4;
    ctx.stroke();

    ctx.fillStyle = col;
    ctx.beginPath();
    ctx.arc(cx, cy, 1.3, 0, Math.PI * 2);
    ctx.fill();
    ctx.restore();
  }

  // Photorealistic AWP ballistic scope when sniper ADS engaged
  drawBallisticSniperScope(ctx, state, width, height);

  // Crisp CS2 diagonal hit-marker X
  if (state.hitMarker && state.hitMarker.age < 0.22) {
    const a = 1.0 - state.hitMarker.age / 0.22;
    const s = 9 + state.hitMarker.age * 20;
    ctx.save();
    ctx.globalAlpha = a;
    ctx.strokeStyle = state.hitMarker.color || "#ef4444";
    ctx.lineWidth = 2.0;
    ctx.beginPath();
    ctx.moveTo(cx - s, cy - s);
    ctx.lineTo(cx - 4, cy - 4);
    ctx.moveTo(cx + s, cy - s);
    ctx.lineTo(cx + 4, cy - 4);
    ctx.moveTo(cx - s, cy + s);
    ctx.lineTo(cx - 4, cy + 4);
    ctx.moveTo(cx + s, cy + s);
    ctx.lineTo(cx + 4, cy + 4);
    ctx.stroke();
    ctx.restore();
  }

  // Minimal floating impact / undo feedback tags
  if (state.floatingTexts && state.floatingTexts.length > 0) {
    ctx.save();
    ctx.font = "700 10px monospace";
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    for (const ft of state.floatingTexts) {
      const a = clamp(1.0 - ft.age / ft.life, 0, 1);
      const fy = cy - 26 - ft.age * 34;
      const tw = ctx.measureText(ft.text).width + 14;
      ctx.globalAlpha = a;
      ctx.fillStyle = "rgba(6, 9, 14, 0.82)";
      ctx.strokeStyle = ft.color || "#93c5fd";
      ctx.lineWidth = 1.1;
      roundedRectPath(ctx, cx - tw * 0.5, fy - 9, tw, 18, 3);
      ctx.fill();
      ctx.stroke();
      ctx.fillStyle = ft.color || "#e2e8f0";
      ctx.fillText(ft.text, cx, fy);
    }
    ctx.restore();
  }

  // Compact live Walkie-Talkie waveform pill ONLY while recording
  if (state.isRecording) {
    const bw = 128;
    const bh = 26;
    const bx = width - bw - 12;
    const by = height - 76;
    ctx.save();
    ctx.fillStyle = "rgba(127, 29, 29, 0.88)";
    ctx.strokeStyle = "#f87171";
    ctx.lineWidth = 1.2;
    roundedRectPath(ctx, bx, by, bw, bh, 4);
    ctx.fill();
    ctx.stroke();

    ctx.strokeStyle = "#fef2f2";
    ctx.lineWidth = 1.4;
    ctx.beginPath();
    const bars = state.vuHistory;
    for (let i = 0; i < bars.length; i += 1) {
      const vx = bx + 10 + (i / Math.max(1, bars.length - 1)) * (bw - 56);
      const amp = clamp(bars[i] * 9.0, 1.5, 9.0);
      const vy = by + bh * 0.5 + (i % 2 === 0 ? -amp : amp);
      if (i === 0) ctx.moveTo(vx, vy);
      else ctx.lineTo(vx, vy);
    }
    ctx.stroke();
    ctx.fillStyle = "#fef2f2";
    ctx.font = "700 10px monospace";
    ctx.textAlign = "right";
    ctx.textBaseline = "middle";
    ctx.fillText(`${state.recElapsedSec.toFixed(1)}s`, bx + bw - 8, by + bh * 0.5);
    ctx.restore();
  }
}
"""

__all__ = ["WEAPONS_HUD_JS"]
