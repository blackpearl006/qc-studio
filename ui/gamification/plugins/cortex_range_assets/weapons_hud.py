"""True 3D down-the-barrel PBR CS2/PUBG weapon viewmodels, ADS optics, AWP ballistic scope & minimal HUD."""

from __future__ import annotations

WEAPONS_HUD_JS = """\
// ---------- Real 3D Down-the-Barrel PBR Foreground Weapon Viewmodels (Three.js sceneVM) ----------
function createThreeViewmodelSystem(THREE) {
  const sceneVM = new THREE.Scene();
  const cameraVM = new THREE.PerspectiveCamera(48, 1.0, 0.015, 8.0);

  // Crisp 3-point tactical weapon lighting (warm top-left key, cool rim, hemisphere + front fill) + muzzle light
  const vmAmb = new THREE.HemisphereLight(0xeef4ff, 0x263244, 1.15);
  sceneVM.add(vmAmb);

  const vmKey = new THREE.DirectionalLight(0xfff1dc, 2.15);
  vmKey.position.set(-1.3, 2.1, 1.8);
  sceneVM.add(vmKey);

  const vmRim = new THREE.DirectionalLight(0x93c5fd, 1.55);
  vmRim.position.set(1.8, 1.1, -1.0);
  sceneVM.add(vmRim);

  const vmFrontFill = new THREE.DirectionalLight(0xdbeafe, 0.85);
  vmFrontFill.position.set(0.25, 0.45, 2.4);
  sceneVM.add(vmFrontFill);

  const vmMuzzleLight = new THREE.PointLight(0xffb454, 0.0, 3.5, 1.6);
  vmMuzzleLight.position.set(0.0, 0.0, -0.72);
  sceneVM.add(vmMuzzleLight);

  // Rich PBR Weapon & Tactical Glove Materials calibrated for PMREM studio reflections
  const mats = {
    gunmetal: new THREE.MeshStandardMaterial({ color: 0x465160, metalness: 0.62, roughness: 0.30, envMapIntensity: 1.35 }),
    darkSteel: new THREE.MeshStandardMaterial({ color: 0x353f4d, metalness: 0.68, roughness: 0.32, envMapIntensity: 1.25 }),
    chrome: new THREE.MeshStandardMaterial({ color: 0x94a3b8, metalness: 0.78, roughness: 0.22, envMapIntensity: 1.45 }),
    brightSteel: new THREE.MeshStandardMaterial({ color: 0xcbd5e1, metalness: 0.82, roughness: 0.18, envMapIntensity: 1.50 }),
    polymer: new THREE.MeshStandardMaterial({ color: 0x2b3340, metalness: 0.12, roughness: 0.68, envMapIntensity: 0.75 }),
    oliveChassis: new THREE.MeshStandardMaterial({ color: 0x3e5243, metalness: 0.18, roughness: 0.56, envMapIntensity: 0.80 }),
    walnut: new THREE.MeshStandardMaterial({ color: 0x8a4f26, metalness: 0.06, roughness: 0.48, envMapIntensity: 0.65 }),
    gloveDark: new THREE.MeshStandardMaterial({ color: 0x424e5d, metalness: 0.10, roughness: 0.66, envMapIntensity: 0.80 }),
    gloveCuff: new THREE.MeshStandardMaterial({ color: 0x556478, metalness: 0.16, roughness: 0.56, envMapIntensity: 0.90 }),
    gloveKnuckle: new THREE.MeshStandardMaterial({ color: 0x8094ac, metalness: 0.40, roughness: 0.34, envMapIntensity: 1.30 }),
    skinAccent: new THREE.MeshStandardMaterial({ color: 0xd0a282, metalness: 0.02, roughness: 0.58, envMapIntensity: 0.55 }),
    tritium: new THREE.MeshBasicMaterial({ color: 0x34f599 }),
    holoRed: new THREE.MeshBasicMaterial({ color: 0xff2d38, transparent: true, opacity: 0.96, side: THREE.DoubleSide }),
    holoCyan: new THREE.MeshBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.96, side: THREE.DoubleSide }),
    opticGlass: new THREE.MeshPhysicalMaterial({
      color: 0x38bdf8,
      transparent: true,
      opacity: 0.15,
      roughness: 0.06,
      metalness: 0.14,
      side: THREE.DoubleSide,
    }),
    lensReflect: new THREE.MeshPhysicalMaterial({
      color: 0x10b981,
      metalness: 0.72,
      roughness: 0.10,
      clearcoat: 1.0,
      envMapIntensity: 1.40,
    }),
    warheadRed: new THREE.MeshStandardMaterial({ color: 0xc83232, metalness: 0.42, roughness: 0.34, envMapIntensity: 1.10 }),
    // Non-violent clinical PBR skins
    nvWhite: new THREE.MeshStandardMaterial({ color: 0xe2eaf4, metalness: 0.38, roughness: 0.24, envMapIntensity: 1.15 }),
    nvAmber: new THREE.MeshStandardMaterial({ color: 0xf59e0b, metalness: 0.52, roughness: 0.26, envMapIntensity: 1.20 }),
    nvCrimson: new THREE.MeshStandardMaterial({ color: 0xe11d48, metalness: 0.52, roughness: 0.28, envMapIntensity: 1.20 }),
    nvCyan: new THREE.MeshStandardMaterial({ color: 0x0ea5e9, metalness: 0.52, roughness: 0.24, envMapIntensity: 1.25 }),
    nvGlove: new THREE.MeshStandardMaterial({ color: 0x2b4d78, metalness: 0.10, roughness: 0.65, envMapIntensity: 0.75 }),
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
    const cMat = nv ? mats.nvWhite : mats.gloveCuff;
    const kMat = nv ? mats.nvCyan : mats.gloveKnuckle;
    const sMat = nv ? mats.nvWhite : mats.skinAccent;
    // Sculpted tactical forearm sleeve + molded Velcro wrist cuff & subtle skin accent
    const arm = addBox(g, 0.066, 0.058, 0.14, gMat, side * 0.012, -0.034, 0.110);
    arm.rotation.x = 0.14;
    arm.rotation.y = -side * 0.14;
    addBox(g, 0.058, 0.048, 0.018, sMat, side * 0.008, -0.018, 0.046);
    addBox(g, 0.066, 0.056, 0.022, cMat, side * 0.009, -0.022, 0.062);
    // Molded palm & raised carbon-polymer knuckle armor bridge with 4 distinct knuckle ridges
    const palmCore = new THREE.Group();
    palmCore.name = "hand_knuckles";
    g.add(palmCore);
    addBox(palmCore, 0.064, 0.052, 0.086, gMat, 0, -0.008, 0.0);
    addBox(palmCore, 0.068, 0.018, 0.046, kMat, 0, 0.020, -0.012);
    for (let k = 0; k < 4; k += 1) {
      const kn = new THREE.Mesh(new THREE.SphereGeometry(0.0105, 8, 6), kMat);
      kn.scale.set(1.0, 0.74, 1.15);
      kn.position.set(-0.021 + k * 0.014, 0.027, -0.022);
      palmCore.add(kn);
    }
    // Articulated 4-finger wrap with phalanx bends & fingertip grip pads
    for (let f = 0; f < 4; f += 1) {
      const fz = -0.020 - f * 0.0165;
      addBox(palmCore, 0.017, 0.034, 0.015, gMat, -side * 0.026, -0.008, fz);
      addBox(palmCore, 0.016, 0.012, 0.013, kMat, -side * 0.028, 0.009, fz);
      addBox(palmCore, 0.015, 0.012, 0.013, sMat, -side * 0.027, -0.025, fz);
    }
    // Angled thumb wrapping over upper rail/grip
    const thumb = addBox(palmCore, 0.020, 0.022, 0.056, gMat, -side * 0.032, 0.020, -0.018);
    thumb.rotation.x = -0.18;
    thumb.rotation.z = side * 0.16;
    addBox(palmCore, 0.018, 0.016, 0.016, sMat, -side * 0.034, 0.023, -0.046);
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
      addBox(slideGroup, 0.046, 0.040, 0.25, nv ? mats.nvAmber : mats.chrome, 0, 0.026, -0.042);
      // Machined top chamfer strip & ejection port recess
      addBox(slideGroup, 0.036, 0.008, 0.24, nv ? mats.nvWhite : mats.gunmetal, 0, 0.046, -0.042);
      addBox(slideGroup, 0.048, 0.014, 0.046, mats.brightSteel, 0.004, 0.036, -0.035);
      // Glowing 3-dot green tritium iron sights (rear notch + front post)
      const rearL = addBox(slideGroup, 0.011, 0.013, 0.012, mats.darkSteel, -0.014, 0.054, 0.068);
      const rearR = addBox(slideGroup, 0.011, 0.013, 0.012, mats.darkSteel, 0.014, 0.054, 0.068);
      const frontP = addBox(slideGroup, 0.006, 0.014, 0.012, mats.darkSteel, 0.0, 0.054, -0.155);
      const dotMat = nv ? mats.holoCyan : mats.tritium;
      addBox(rearL, 0.0045, 0.0045, 0.003, dotMat, 0, 0.001, 0.006);
      addBox(rearR, 0.0045, 0.0045, 0.003, dotMat, 0, 0.001, 0.006);
      addBox(frontP, 0.0045, 0.0045, 0.003, dotMat, 0, 0.001, 0.006);

      // Brushed tactical suppressor barrel + machined collar
      addCyl(root, 0.016, 0.016, 0.19, 14, nv ? mats.nvWhite : mats.gunmetal, 0, 0.026, -0.255);
      addCyl(root, 0.0175, 0.0175, 0.022, 14, mats.chrome, 0, 0.026, -0.175);
      addCyl(root, 0.009, 0.009, 0.01, 10, mats.polymer, 0, 0.026, -0.352);

      // Double-hand weaver tactical grip clearly visible in hip-fire
      const rHand = buildGlovedHand(1, nv);
      rHand.name = "firing_hand";
      rHand.position.set(0.016, -0.026, 0.016);
      rHand.rotation.set(0.10, -0.06, 0.05);
      const lHand = buildGlovedHand(-1, nv);
      lHand.name = "support_hand";
      lHand.position.set(-0.028, -0.028, -0.016);
      lHand.rotation.set(0.08, 0.34, -0.16);
      root.add(rHand, lHand);

      hipPos.set(0.145, -0.232, -0.56);
      adsPos.set(0.0, -0.055, -0.32);
      muzzleLocal.set(0.0, 0.026, -0.37);
    } else if (key === "m15") {
      // M4A1-S Tactical Carbine with brushed steel Picatinny rails & sleek beveled EOTech EXPS3 optic!
      addBox(root, 0.056, 0.062, 0.26, bodyMetal, 0, 0.0, 0.0); // upper/lower receiver
      addBox(root, 0.050, 0.010, 0.26, mats.chrome, 0, 0.036, -0.01); // machined Picatinny top rail
      for (let t = 0; t < 6; t += 1) {
        addBox(root, 0.042, 0.005, 0.014, mats.brightSteel, 0, 0.042, 0.08 - t * 0.042);
      }
      addBox(root, 0.054, 0.054, 0.28, nv ? mats.nvCrimson : mats.darkSteel, 0, 0.005, -0.27); // quad-rail handguard
      addBox(root, 0.044, 0.008, 0.26, mats.chrome, 0, 0.035, -0.27); // forend brushed top rail
      // Rail vent slots
      for (let v = 0; v < 4; v += 1) {
        addBox(root, 0.058, 0.012, 0.026, mats.polymer, 0, 0.005, -0.17 - v * 0.055);
      }
      // Silenced M4A1-S barrel with brushed machined steel suppressor collar
      addCyl(root, 0.017, 0.017, 0.26, 14, nv ? mats.nvWhite : mats.chrome, 0, 0.008, -0.53);
      addCyl(root, 0.0195, 0.0195, 0.028, 14, mats.gunmetal, 0, 0.008, -0.42);
      // Curved magazine + pistol grip + stock buffer
      const mag = addBox(root, 0.034, 0.14, 0.066, mats.polymer, 0, -0.095, -0.08);
      mag.rotation.x = 0.16;
      const grip = addBox(root, 0.038, 0.10, 0.052, mats.polymer, 0, -0.075, 0.08);
      grip.rotation.x = -0.26;
      addCyl(root, 0.024, 0.026, 0.18, 12, mats.polymer, 0, 0.005, 0.22);

      // Reciprocating brushed-steel bolt carrier visible in right ejection port
      boltGroup = new THREE.Group();
      addBox(boltGroup, 0.012, 0.022, 0.075, mats.brightSteel, 0.028, 0.012, -0.02);
      root.add(boltGroup);

      // Sleek, slim, beveled brushed-gunmetal EOTech holographic sight (open glass, crisp red circle+dot!)
      const eotech = new THREE.Group();
      eotech.name = "eotech_optic";
      eotech.position.set(0, 0.064, -0.055);
      root.add(eotech);
      addBox(eotech, 0.044, 0.010, 0.066, mats.gunmetal, 0, -0.018, 0); // slim rail mount base
      addBox(eotech, 0.048, 0.0035, 0.064, mats.chrome, 0, -0.012, 0); // machined steel deck trim
      addBox(eotech, 0.0042, 0.044, 0.046, mats.gunmetal, -0.026, 0.012, 0); // slim left hood wall
      addBox(eotech, 0.0042, 0.044, 0.046, mats.gunmetal, 0.026, 0.012, 0); // slim right hood wall
      addBox(eotech, 0.056, 0.0042, 0.046, mats.chrome, 0, 0.034, 0); // sleek brushed top bridge
      // Subtle beveled top corner accents
      addBox(eotech, 0.006, 0.006, 0.048, mats.brightSteel, -0.025, 0.032, 0);
      addBox(eotech, 0.006, 0.006, 0.048, mats.brightSteel, 0.025, 0.032, 0);
      const glassPane = new THREE.Mesh(new THREE.PlaneGeometry(0.048, 0.040), mats.opticGlass);
      glassPane.position.set(0, 0.012, -0.004);
      eotech.add(glassPane);
      const reticleMat = nv ? mats.holoCyan : mats.holoRed;
      const holoRing = new THREE.Mesh(new THREE.RingGeometry(0.0092, 0.0106, 28), reticleMat);
      holoRing.position.set(0, 0.012, -0.003);
      const holoDot = new THREE.Mesh(new THREE.CircleGeometry(0.0018, 12), reticleMat);
      holoDot.position.set(0, 0.012, -0.002);
      // 4 crisp cardinal holographic stadia ticks around the ring
      addBox(eotech, 0.0012, 0.0042, 0.001, reticleMat, 0, 0.024, -0.002);
      addBox(eotech, 0.0012, 0.0042, 0.001, reticleMat, 0, 0.000, -0.002);
      addBox(eotech, 0.0042, 0.0012, 0.001, reticleMat, -0.012, 0.012, -0.002);
      addBox(eotech, 0.0042, 0.0012, 0.001, reticleMat, 0.012, 0.012, -0.002);
      eotech.add(holoRing, holoDot);

      // Sculpted tactical gloved hands (right firing grip, left C-clamp handguard hold — clearly visible in hip-fire!)
      const rHand = buildGlovedHand(1, nv);
      rHand.name = "firing_hand";
      rHand.position.set(0.020, -0.024, 0.016);
      rHand.rotation.set(0.12, -0.08, 0.06);
      const lHand = buildGlovedHand(-1, nv);
      lHand.name = "support_hand";
      lHand.position.set(-0.042, -0.012, -0.215);
      lHand.rotation.set(0.06, 0.24, -0.30);
      root.add(rHand, lHand);

      hipPos.set(0.140, -0.246, -0.60);
      adsPos.set(0.0, -0.076, -0.32);
      muzzleLocal.set(0.0, 0.008, -0.68);
    } else if (key === "ak47") {
      // AK-47 with stamped gunmetal receiver, oiled walnut wood furniture & brushed steel hardware!
      addBox(root, 0.056, 0.068, 0.26, mats.gunmetal, 0, 0.0, 0.0); // stamped receiver
      addBox(root, 0.050, 0.022, 0.24, mats.chrome, 0, 0.036, 0.005); // ribbed brushed dust cover
      // Oiled walnut wood stock + lower & upper handguard!
      const stock = addBox(root, 0.046, 0.078, 0.22, mats.walnut, 0, -0.016, 0.23);
      stock.rotation.x = -0.10;
      addBox(root, 0.054, 0.046, 0.22, mats.walnut, 0, -0.006, -0.24);
      addCyl(root, 0.022, 0.022, 0.19, 12, mats.walnut, 0, 0.028, -0.23);
      // Gas tube + brushed barrel + slant compensator
      addCyl(root, 0.012, 0.012, 0.12, 10, mats.gunmetal, 0, 0.028, -0.37);
      addCyl(root, 0.012, 0.013, 0.30, 12, mats.chrome, 0, 0.002, -0.49);
      addCyl(root, 0.016, 0.014, 0.055, 10, mats.brightSteel, 0, 0.002, -0.65);
      // Iconic curved steel banana magazine
      const mag1 = addBox(root, 0.034, 0.11, 0.068, mats.darkSteel, 0, -0.085, -0.09);
      mag1.rotation.x = 0.22;
      const mag2 = addBox(root, 0.034, 0.095, 0.064, mats.darkSteel, 0, -0.165, -0.12);
      mag2.rotation.x = 0.44;
      const grip = addBox(root, 0.036, 0.095, 0.050, mats.walnut, 0, -0.072, 0.085);
      grip.rotation.x = -0.26;

      // Reciprocating chrome charging handle
      boltGroup = new THREE.Group();
      addBox(boltGroup, 0.038, 0.014, 0.048, mats.brightSteel, 0.032, 0.024, -0.04);
      root.add(boltGroup);

      // Rear tangent iron sight notch + hooded front sight post
      addBox(root, 0.014, 0.014, 0.032, mats.darkSteel, -0.012, 0.054, -0.095);
      addBox(root, 0.014, 0.014, 0.032, mats.darkSteel, 0.012, 0.054, -0.095);
      addBox(root, 0.005, 0.036, 0.014, mats.darkSteel, 0.0, 0.034, -0.59);
      const frontRing = new THREE.Mesh(new THREE.TorusGeometry(0.016, 0.0035, 8, 16), mats.chrome);
      frontRing.position.set(0, 0.048, -0.59);
      root.add(frontRing);
      addBox(root, 0.004, 0.012, 0.004, mats.tritium, 0, 0.048, -0.59);

      const rHand = buildGlovedHand(1, nv);
      rHand.name = "firing_hand";
      rHand.position.set(0.020, -0.024, 0.018);
      rHand.rotation.set(0.12, -0.08, 0.06);
      const lHand = buildGlovedHand(-1, nv);
      lHand.name = "support_hand";
      lHand.position.set(-0.042, -0.014, -0.210);
      lHand.rotation.set(0.06, 0.24, -0.28);
      root.add(rHand, lHand);

      hipPos.set(0.140, -0.246, -0.60);
      adsPos.set(0.0, -0.052, -0.28);
      muzzleLocal.set(0.0, 0.002, -0.69);
    } else if (key === "sniper") {
      // AWP / M24 Precision Bolt-Action Sniper Rifle
      addBox(root, 0.062, 0.074, 0.36, nv ? mats.nvCyan : mats.oliveChassis, 0, -0.006, -0.06);
      addBox(root, 0.052, 0.046, 0.28, mats.gunmetal, 0, 0.026, -0.04);
      // Heavy free-float fluted brushed-steel barrel + radial muzzle brake
      addCyl(root, 0.015, 0.019, 0.56, 14, mats.chrome, 0, 0.028, -0.48);
      addBox(root, 0.036, 0.030, 0.075, mats.gunmetal, 0, 0.028, -0.78);
      // Articulated chrome bolt handle
      boltGroup = new THREE.Group();
      boltGroup.position.set(0.028, 0.026, 0.04);
      addBox(boltGroup, 0.042, 0.010, 0.014, mats.brightSteel, 0.020, 0, 0);
      const knob = new THREE.Mesh(new THREE.SphereGeometry(0.012, 10, 8), mats.brightSteel);
      knob.position.set(0.044, -0.004, 0);
      boltGroup.add(knob);
      root.add(boltGroup);
      // Mounted variable ballistic optic scope
      addBox(root, 0.018, 0.028, 0.022, mats.chrome, 0, 0.058, -0.14);
      addBox(root, 0.018, 0.028, 0.022, mats.chrome, 0, 0.058, 0.02);
      addCyl(root, 0.022, 0.022, 0.28, 16, mats.gunmetal, 0, 0.084, -0.07);
      addCyl(root, 0.032, 0.023, 0.09, 16, mats.chrome, 0, 0.084, -0.24);
      addCyl(root, 0.026, 0.023, 0.07, 16, mats.chrome, 0, 0.084, 0.09);
      const lens = new THREE.Mesh(new THREE.CircleGeometry(0.023, 16), mats.lensReflect);
      lens.position.set(0, 0.084, 0.126);
      root.add(lens);
      // Folded bipod legs
      addCyl(root, 0.007, 0.007, 0.18, 8, mats.chrome, -0.036, -0.034, -0.34);
      addCyl(root, 0.007, 0.007, 0.18, 8, mats.chrome, 0.036, -0.034, -0.34);

      const rHand = buildGlovedHand(1, nv);
      rHand.name = "firing_hand";
      rHand.position.set(0.022, -0.024, 0.022);
      rHand.rotation.set(0.12, -0.06, 0.05);
      const lHand = buildGlovedHand(-1, nv);
      lHand.name = "support_hand";
      lHand.position.set(-0.044, -0.016, -0.205);
      lHand.rotation.set(0.06, 0.22, -0.26);
      root.add(rHand, lHand);

      hipPos.set(0.150, -0.246, -0.62);
      adsPos.set(0.0, -0.084, -0.26);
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
      rHand.name = "firing_hand";
      rHand.position.set(0.026, -0.032, -0.045);
      rHand.rotation.set(0.10, -0.06, 0.05);
      const lHand = buildGlovedHand(-1, nv);
      lHand.name = "support_hand";
      lHand.position.set(-0.040, -0.028, -0.225);
      lHand.rotation.set(0.06, 0.24, -0.24);
      root.add(rHand, lHand);

      hipPos.set(0.165, -0.228, -0.56);
      adsPos.set(0.04, -0.10, -0.36);
      muzzleLocal.set(0.0, 0.02, -0.76);
    } else if (key === "tank" || key === "torpedo") {
      // Heavy Cannon / Hydro-Torpedo Launch Tube
      const tubeMat = key === "torpedo" ? mats.nvCyan : nv ? mats.nvWhite : mats.chrome;
      addBox(root, 0.12, 0.10, 0.34, mats.gunmetal, 0, -0.01, -0.02);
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
      rHand.name = "firing_hand";
      rHand.position.set(0.046, -0.036, 0.005);
      rHand.rotation.set(0.10, -0.08, 0.06);
      const lHand = buildGlovedHand(-1, nv);
      lHand.name = "support_hand";
      lHand.position.set(-0.048, -0.032, -0.205);
      lHand.rotation.set(0.06, 0.24, -0.26);
      root.add(rHand, lHand);
      hipPos.set(0.165, -0.235, -0.58);
      adsPos.set(0.06, -0.12, -0.38);
      muzzleLocal.set(0.0, 0.015, -0.70);
    } else {
      // F-35 Tactical Laser Target Designator (binocular laser optics + glowing targeting screen!)
      addBox(root, 0.14, 0.088, 0.16, mats.gunmetal, 0, 0.0, -0.08);
      addCyl(root, 0.026, 0.028, 0.10, 14, mats.chrome, -0.034, 0.016, -0.18);
      addCyl(root, 0.026, 0.028, 0.10, 14, mats.chrome, 0.034, 0.016, -0.18);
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
      rHand.name = "firing_hand";
      rHand.position.set(0.068, -0.032, -0.045);
      rHand.rotation.set(0.08, -0.10, 0.10);
      const lHand = buildGlovedHand(-1, nv);
      lHand.name = "support_hand";
      lHand.position.set(-0.068, -0.032, -0.045);
      lHand.rotation.set(0.08, 0.10, -0.10);
      root.add(rHand, lHand);

      hipPos.set(0.155, -0.205, -0.48);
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

  const adaptiveHipPos = new THREE.Vector3();

  function update(dt, state, aspect) {
    const safeAspect = Math.max(0.32, Number(aspect) || 0.75);
    const rig = ensureRig(state);
    const ads = clamp(state.adsBlend || 0, 0, 1);

    // Adaptive CS2/PUBG viewmodel FOV & hip framing across narrow portrait (0.48) to wide desktop (1.3+)
    const hipFov = clamp(52.0 + Math.max(0, 0.95 - safeAspect) * 28.0, 50.0, 65.0);
    const targetVmFov = lerp(hipFov, 46.0, ads);
    if (Math.abs(cameraVM.aspect - safeAspect) > 0.002 || Math.abs(cameraVM.fov - targetVmFov) > 0.05) {
      cameraVM.aspect = safeAspect;
      cameraVM.fov = targetVmFov;
      cameraVM.updateProjectionMatrix();
    }

    const extraBackZ = clamp((0.82 - safeAspect) * 0.18, 0.0, 0.065);
    const hipZ = rig.hipPos.z - extraBackZ;
    const depth = Math.abs(hipZ);
    const halfH = depth * Math.tan((hipFov * Math.PI) / 360.0);
    const halfW = halfH * safeAspect;
    // Keep optic 100% clear of NEXT ▶ steel target while framing receiver, rails, barrel & BOTH gloved hands cleanly
    const xRatio = lerp(0.36, 0.43, clamp((safeAspect - 0.48) / 0.60, 0, 1));
    const maxHipX = Math.max(0.064, halfW * xRatio);
    const hipX = Math.min(rig.hipPos.x, maxHipX);
    const hipY = clamp(rig.hipPos.y, -halfH * 0.80, -halfH * 0.70);
    adaptiveHipPos.set(hipX, hipY, hipZ);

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

    rig.root.position.lerpVectors(adaptiveHipPos, rig.adsPos, ads);
    rig.root.position.x += swayX * (1.0 - ads * 0.72) + bobX;
    rig.root.position.y += swayY * (1.0 - ads * 0.72) + bobY - rec * 0.012;
    rig.root.position.z += kickZ;

    const hipInwardYaw = lerp(0.14, 0.08, clamp((safeAspect - 0.48) / 0.55, 0, 1));
    rig.root.rotation.x = lerp(-0.045, 0.0, ads) + kickPitch + swayY * 0.85;
    rig.root.rotation.y = lerp(hipInwardYaw, 0.0, ads) + swayX * 0.95;
    rig.root.rotation.z = lerp(-0.04, 0.0, ads) + swayX * -0.45;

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
    if (!activeRig) return new THREE.Vector3(0.14, -0.14, -0.82);
    return activeRig.muzzleLocal.clone().applyQuaternion(activeRig.root.quaternion).add(activeRig.root.position);
  }

  function getActiveRootPosition() {
    return activeRig ? activeRig.root.position.clone() : new THREE.Vector3(0.14, -0.16, -0.48);
  }

  function getActiveRig() {
    return activeRig;
  }

  function dispose() {
    rigCache.clear();
    activeRig = null;
  }

  return { sceneVM, cameraVM, update, getMuzzleOffsetLocal, getActiveRootPosition, getActiveRig, dispose };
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
