import React, { useEffect, useRef, useState } from 'react';

/**
 * DataConstellationCanvas — Quantitative Observatory 3D Vector-Space Lattice
 *
 * Lightweight, GPU-friendly Three.js WebGL backdrop rendering an architectural
 * optical prism core surrounded by a 3D semantic embedding lattice, crisp k-NN
 * connecting edges, orbital calibration rings, and calmly drifting telemetry packets.
 *
 * Safety & Accessibility guarantees:
 * - Strictly SSR / Node-test safe (dynamic import of tree-shaken Three.js primitives
 *   inside useEffect, guarded against missing `window`, `document`, or `WebGLRenderingContext`).
 * - Graceful pure-CSS architectural fallback when WebGL is unavailable.
 * - Full `prefers-reduced-motion` compliance (renders one static crisp frame,
 *   zero animation loop or pointer parallax).
 * - Pauses rendering automatically when offscreen or tab-hidden.
 * - Complete GPU resource disposal on unmount (geometries, materials, textures, renderer).
 *
 * @param {'hero' | 'auth'} variant - Spatial framing & density preset
 * @param {string} className - Optional wrapper classes
 */
export default function DataConstellationCanvas({ variant = 'hero', className = '' }) {
  const containerRef = useRef(null);
  const [webglReady, setWebglReady] = useState(false);

  useEffect(() => {
    // Guard against SSR / Node unit-test environments
    if (
      typeof window === 'undefined' ||
      typeof document === 'undefined' ||
      typeof window.WebGLRenderingContext === 'undefined'
    ) {
      return undefined;
    }

    const container = containerRef.current;
    if (!container) return undefined;

    let disposed = false;
    let rafId = null;
    let renderer = null;
    let resizeObserver = null;
    let intersectionObserver = null;
    let mediaQuery = null;
    let isVisible = true;
    let isDocumentVisible = document.visibilityState !== 'hidden';
    let reducedMotion =
      typeof window.matchMedia === 'function' &&
      window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    const disposables = [];
    const pointerTarget = { x: 0, y: 0 };
    const pointerCurrent = { x: 0, y: 0 };

    // Crisp luminous radial sprite texture for circular vector nodes
    const createNodeSpriteTexture = (CanvasTexture) => {
      const size = 64;
      const canvas = document.createElement('canvas');
      canvas.width = size;
      canvas.height = size;
      const ctx = canvas.getContext('2d');
      if (!ctx) return null;

      const center = size / 2;
      const gradient = ctx.createRadialGradient(center, center, 1, center, center, center);
      gradient.addColorStop(0.0, 'rgba(255, 255, 255, 1.0)');
      gradient.addColorStop(0.32, 'rgba(255, 255, 255, 0.92)');
      gradient.addColorStop(0.64, 'rgba(255, 255, 255, 0.28)');
      gradient.addColorStop(1.0, 'rgba(255, 255, 255, 0.0)');

      ctx.fillStyle = gradient;
      ctx.fillRect(0, 0, size, size);

      const texture = new CanvasTexture(canvas);
      texture.needsUpdate = true;
      disposables.push(texture);
      return texture;
    };

    // Deterministic PRNG (Mulberry32) so the lattice composition is always balanced & intentional
    const createRng = (seed) => {
      let s = seed >>> 0;
      return () => {
        s = (s + 0x6d2b79f5) | 0;
        let t = Math.imul(s ^ (s >>> 15), 1 | s);
        t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
        return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
      };
    };

    const handlePointerMove = (e) => {
      if (reducedMotion) return;
      const w = window.innerWidth || 1;
      const h = window.innerHeight || 1;
      pointerTarget.x = (e.clientX / w - 0.5) * 2;
      pointerTarget.y = -(e.clientY / h - 0.5) * 2;
    };

    const handlePointerLeave = () => {
      pointerTarget.x = 0;
      pointerTarget.y = 0;
    };

    let renderSingleFrame = null;
    let startLoop = null;
    let stopLoop = null;

    const handleVisibilityChange = () => {
      isDocumentVisible = document.visibilityState !== 'hidden';
      if (isDocumentVisible && isVisible && !reducedMotion) {
        startLoop?.();
      } else {
        stopLoop?.();
      }
    };

    const handleReducedMotionChange = (e) => {
      reducedMotion = Boolean(e.matches);
      if (reducedMotion) {
        stopLoop?.();
        pointerTarget.x = 0;
        pointerTarget.y = 0;
        renderSingleFrame?.();
      } else if (isVisible && isDocumentVisible) {
        startLoop?.();
      }
    };

    (async () => {
      let THREE;
      try {
        THREE = await import('./threeLatticeRuntime');
      } catch {
        return;
      }
      if (disposed || !container) return;

      // Probe & initialize WebGLRenderer safely
      try {
        renderer = new THREE.WebGLRenderer({
          alpha: true,
          antialias: true,
          powerPreference: 'high-performance',
        });
      } catch {
        return;
      }

      if (disposed || !container) {
        renderer.dispose();
        return;
      }

      const initialWidth = Math.max(container.clientWidth || window.innerWidth || 800, 1);
      const initialHeight = Math.max(container.clientHeight || window.innerHeight || 500, 1);
      const maxDpr = Math.min(window.devicePixelRatio || 1, 1.75);

      renderer.setPixelRatio(maxDpr);
      renderer.setSize(initialWidth, initialHeight, false);
      renderer.setClearColor(0x000000, 0);

      const canvas = renderer.domElement;
      canvas.style.width = '100%';
      canvas.style.height = '100%';
      canvas.style.display = 'block';
      canvas.setAttribute('aria-hidden', 'true');
      container.appendChild(canvas);

      // ── Scene & Camera ────────────────────────────────────────────────
      const scene = new THREE.Scene();
      scene.fog = new THREE.FogExp2(0x111215, variant === 'auth' ? 0.048 : 0.054);

      const camera = new THREE.PerspectiveCamera(45, initialWidth / initialHeight, 0.1, 60);

      const applyCameraFraming = (width) => {
        if (variant === 'auth') {
          const isDesktopSplit = width >= 1024;
          // Frame the optical prism along the split observatory axis on desktop
          // and behind the top brand mark on narrow mobile screens.
          camera.position.set(isDesktopSplit ? 1.15 : 0, isDesktopSplit ? 0.15 : -0.75, isDesktopSplit ? 7.3 : 8.0);
          camera.lookAt(isDesktopSplit ? -0.35 : 0, isDesktopSplit ? 0 : 0.45, 0);
        } else {
          camera.position.set(0, 0.15, 7.6);
          camera.lookAt(0, 0.35, 0);
        }
      };
      applyCameraFraming(initialWidth);

      const rootGroup = new THREE.Group();
      scene.add(rootGroup);

      // Brand Palette Tokens (matching tailwind.config.cjs)
      const COLOR_LIME = new THREE.Color('#d4f237');
      const COLOR_IVORY = new THREE.Color('#f5f4ef');
      const COLOR_TERRACOTTA = new THREE.Color('#e06d53');
      const COLOR_SLATE = new THREE.Color('#64748b');

      // ── 1. Architectural Optical Prism Core ───────────────────────────
      const prismGroup = new THREE.Group();
      if (variant === 'hero') {
        prismGroup.position.set(0, 0.85, -0.4);
      } else {
        prismGroup.position.set(-0.35, 0.25, -0.35);
      }
      rootGroup.add(prismGroup);

      const outerOctaGeo = new THREE.OctahedronGeometry(variant === 'auth' ? 1.72 : 1.85, 0);
      outerOctaGeo.scale(0.86, 1.4, 0.86);
      disposables.push(outerOctaGeo);

      const outerEdgesGeo = new THREE.EdgesGeometry(outerOctaGeo);
      disposables.push(outerEdgesGeo);

      const outerEdgesMat = new THREE.LineBasicMaterial({
        color: COLOR_LIME,
        transparent: true,
        opacity: variant === 'auth' ? 0.62 : 0.56,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      disposables.push(outerEdgesMat);
      const outerPrismWire = new THREE.LineSegments(outerEdgesGeo, outerEdgesMat);
      prismGroup.add(outerPrismWire);

      const coreGlassMat = new THREE.MeshBasicMaterial({
        color: 0x202730,
        transparent: true,
        opacity: 0.24,
        side: THREE.DoubleSide,
        depthWrite: false,
      });
      disposables.push(coreGlassMat);
      const coreGlassMesh = new THREE.Mesh(outerOctaGeo, coreGlassMat);
      prismGroup.add(coreGlassMesh);

      // Inner counter-rotating prism facet
      const innerOctaGeo = new THREE.OctahedronGeometry(variant === 'auth' ? 0.96 : 1.04, 0);
      innerOctaGeo.scale(0.84, 1.32, 0.84);
      disposables.push(innerOctaGeo);

      const innerEdgesGeo = new THREE.EdgesGeometry(innerOctaGeo);
      disposables.push(innerEdgesGeo);

      const innerEdgesMat = new THREE.LineBasicMaterial({
        color: COLOR_IVORY,
        transparent: true,
        opacity: 0.44,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      disposables.push(innerEdgesMat);
      const innerPrismWire = new THREE.LineSegments(innerEdgesGeo, innerEdgesMat);
      prismGroup.add(innerPrismWire);

      // Hairline equatorial calibration rings
      const buildCalibrationRing = (radius, color, opacity, rotX, rotZ) => {
        const segments = 96;
        const pts = [];
        for (let i = 0; i < segments; i += 1) {
          const theta = (i / segments) * Math.PI * 2;
          pts.push(new THREE.Vector3(Math.cos(theta) * radius, 0, Math.sin(theta) * radius));
        }
        const geo = new THREE.BufferGeometry().setFromPoints(pts);
        const mat = new THREE.LineBasicMaterial({
          color,
          transparent: true,
          opacity,
          blending: THREE.AdditiveBlending,
          depthWrite: false,
        });
        disposables.push(geo, mat);
        const loop = new THREE.LineLoop(geo, mat);
        loop.rotation.x = rotX;
        loop.rotation.z = rotZ;
        return loop;
      };

      const ringPrimary = buildCalibrationRing(
        variant === 'auth' ? 2.65 : 2.95,
        COLOR_LIME,
        0.28,
        Math.PI * 0.34,
        -0.22
      );
      const ringSecondary = buildCalibrationRing(
        variant === 'auth' ? 3.55 : 3.9,
        COLOR_IVORY,
        0.18,
        -Math.PI * 0.28,
        0.3
      );
      prismGroup.add(ringPrimary, ringSecondary);

      // ── 2. 3D Semantic Vector-Space Point Lattice ─────────────────────
      const rng = createRng(variant === 'auth' ? 20260417 : 20260911);
      const nodeCount = variant === 'auth' ? 112 : 124;
      const basePositions = [];
      const nodeColors = [];
      const nodePhases = [];

      const positionsArr = new Float32Array(nodeCount * 3);
      const colorsArr = new Float32Array(nodeCount * 3);

      for (let i = 0; i < nodeCount; i += 1) {
        let x;
        let y;
        let z;

        if (i < Math.floor(nodeCount * 0.45)) {
          // Layered analytical manifold coordinates
          const phi = Math.acos(1 - (2 * (i + 0.5)) / Math.floor(nodeCount * 0.45));
          const theta = Math.PI * (1 + Math.sqrt(5)) * i;
          const r = 2.35 + rng() * 2.15;
          x = r * Math.sin(phi) * Math.cos(theta) * 1.42;
          y = r * Math.cos(phi) * 0.96 + (variant === 'hero' ? 0.5 : 0);
          z = r * Math.sin(phi) * Math.sin(theta) * 0.95;
        } else {
          // Wide-field vector clusters fanning across the observatory plane
          const spreadX = variant === 'auth' ? 11.4 : 12.6;
          const spreadY = variant === 'auth' ? 6.6 : 5.8;
          const spreadZ = 4.6;
          x = (rng() - 0.5) * spreadX;
          y = (rng() - 0.5) * spreadY + (variant === 'hero' ? 0.4 : 0);
          z = (rng() - 0.5) * spreadZ - 0.4;
          const dist = Math.hypot(x, y, z);
          if (dist < 1.9) {
            const boost = 2.2 / Math.max(dist, 0.25);
            x *= boost;
            y *= boost;
          }
        }

        const vec = new THREE.Vector3(x, y, z);
        basePositions.push(vec);
        positionsArr[i * 3] = x;
        positionsArr[i * 3 + 1] = y;
        positionsArr[i * 3 + 2] = z;

        const roll = rng();
        const col =
          roll < 0.28
            ? COLOR_LIME
            : roll < 0.4
              ? COLOR_TERRACOTTA
              : COLOR_IVORY;

        nodeColors.push(col);
        colorsArr[i * 3] = col.r;
        colorsArr[i * 3 + 1] = col.g;
        colorsArr[i * 3 + 2] = col.b;

        nodePhases.push({
          speed: 0.35 + rng() * 0.55,
          amp: 0.04 + rng() * 0.09,
          offset: rng() * Math.PI * 2,
        });
      }

      const pointsGeo = new THREE.BufferGeometry();
      pointsGeo.setAttribute('position', new THREE.BufferAttribute(positionsArr, 3));
      pointsGeo.setAttribute('color', new THREE.BufferAttribute(colorsArr, 3));
      disposables.push(pointsGeo);

      const spriteTexture = createNodeSpriteTexture(THREE.CanvasTexture);
      const pointsMat = new THREE.PointsMaterial({
        size: variant === 'auth' ? 0.21 : 0.2,
        map: spriteTexture || undefined,
        vertexColors: true,
        transparent: true,
        opacity: 0.94,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
        sizeAttenuation: true,
      });
      disposables.push(pointsMat);

      const latticePoints = new THREE.Points(pointsGeo, pointsMat);
      rootGroup.add(latticePoints);

      // ── 3. Crisp k-NN Connecting Lattice Edges ────────────────────────
      const maxEdgeDistance = variant === 'auth' ? 2.25 : 2.38;
      const edgePairs = [];

      for (let i = 0; i < nodeCount; i += 1) {
        let linksForNode = 0;
        for (let j = i + 1; j < nodeCount; j += 1) {
          if (linksForNode >= 3) break;
          const d = basePositions[i].distanceTo(basePositions[j]);
          if (d > 0.45 && d < maxEdgeDistance) {
            edgePairs.push([i, j, d]);
            linksForNode += 1;
          }
        }
      }

      const edgePositions = new Float32Array(edgePairs.length * 6);
      const edgeColors = new Float32Array(edgePairs.length * 6);

      edgePairs.forEach(([i, j, d], idx) => {
        const a = basePositions[i];
        const b = basePositions[j];
        const fade = Math.max(0.32, 1 - d / maxEdgeDistance);
        const colA = nodeColors[i].clone().lerp(COLOR_SLATE, 0.25).multiplyScalar(fade);
        const colB = nodeColors[j].clone().lerp(COLOR_SLATE, 0.25).multiplyScalar(fade);

        const o = idx * 6;
        edgePositions[o] = a.x;
        edgePositions[o + 1] = a.y;
        edgePositions[o + 2] = a.z;
        edgePositions[o + 3] = b.x;
        edgePositions[o + 4] = b.y;
        edgePositions[o + 5] = b.z;

        edgeColors[o] = colA.r;
        edgeColors[o + 1] = colA.g;
        edgeColors[o + 2] = colA.b;
        edgeColors[o + 3] = colB.r;
        edgeColors[o + 4] = colB.g;
        edgeColors[o + 5] = colB.b;
      });

      const edgesGeo = new THREE.BufferGeometry();
      edgesGeo.setAttribute('position', new THREE.BufferAttribute(edgePositions, 3));
      edgesGeo.setAttribute('color', new THREE.BufferAttribute(edgeColors, 3));
      disposables.push(edgesGeo);

      const edgesMat = new THREE.LineBasicMaterial({
        vertexColors: true,
        transparent: true,
        opacity: variant === 'auth' ? 0.36 : 0.34,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
      });
      disposables.push(edgesMat);

      const latticeEdges = new THREE.LineSegments(edgesGeo, edgesMat);
      rootGroup.add(latticeEdges);

      // ── 4. Flowing Telemetry Data Pulses along Lattice Edges ──────────
      const pulseCount = Math.min(18, edgePairs.length);
      const pulseEdges = [];
      for (let p = 0; p < pulseCount; p += 1) {
        const pairIdx = Math.floor((p / Math.max(pulseCount, 1)) * edgePairs.length);
        pulseEdges.push({
          pair: edgePairs[pairIdx],
          speed: 0.22 + (p % 4) * 0.07,
          phase: (p * 0.37) % 1,
        });
      }

      const pulsePositions = new Float32Array(pulseCount * 3);
      const pulseColors = new Float32Array(pulseCount * 3);
      for (let p = 0; p < pulseCount; p += 1) {
        const col = p % 4 === 0 ? COLOR_TERRACOTTA : COLOR_LIME;
        pulseColors[p * 3] = col.r;
        pulseColors[p * 3 + 1] = col.g;
        pulseColors[p * 3 + 2] = col.b;
      }

      const pulseGeo = new THREE.BufferGeometry();
      pulseGeo.setAttribute('position', new THREE.BufferAttribute(pulsePositions, 3));
      pulseGeo.setAttribute('color', new THREE.BufferAttribute(pulseColors, 3));
      disposables.push(pulseGeo);

      const pulseMat = new THREE.PointsMaterial({
        size: 0.29,
        map: spriteTexture || undefined,
        vertexColors: true,
        transparent: true,
        opacity: 1,
        blending: THREE.AdditiveBlending,
        depthWrite: false,
        sizeAttenuation: true,
      });
      disposables.push(pulseMat);

      const pulsePoints = new THREE.Points(pulseGeo, pulseMat);
      rootGroup.add(pulsePoints);

      // ── Render & Animation Loop ───────────────────────────────────────
      const startTime = performance.now();

      const updateSceneAtTime = (elapsedSec, applyParallax) => {
        prismGroup.rotation.y = elapsedSec * 0.16;
        prismGroup.rotation.x = Math.sin(elapsedSec * 0.22) * 0.14;
        innerPrismWire.rotation.y = -elapsedSec * 0.28;
        innerPrismWire.rotation.z = elapsedSec * 0.14;

        ringPrimary.rotation.z = -0.22 + elapsedSec * 0.06;
        ringSecondary.rotation.z = 0.3 - elapsedSec * 0.045;

        if (applyParallax) {
          pointerCurrent.x += (pointerTarget.x - pointerCurrent.x) * 0.045;
          pointerCurrent.y += (pointerTarget.y - pointerCurrent.y) * 0.045;
        } else {
          pointerCurrent.x = 0;
          pointerCurrent.y = 0;
        }

        rootGroup.rotation.y = elapsedSec * 0.035 + pointerCurrent.x * 0.14;
        rootGroup.rotation.x = pointerCurrent.y * 0.09;

        const posAttr = pointsGeo.attributes.position;
        const posArr = posAttr.array;
        for (let i = 0; i < nodeCount; i += 1) {
          const base = basePositions[i];
          const ph = nodePhases[i];
          const dy = Math.sin(elapsedSec * ph.speed + ph.offset) * ph.amp;
          const dx = Math.cos(elapsedSec * ph.speed * 0.7 + ph.offset) * ph.amp * 0.6;
          posArr[i * 3] = base.x + dx;
          posArr[i * 3 + 1] = base.y + dy;
          posArr[i * 3 + 2] = base.z;
        }
        posAttr.needsUpdate = true;

        const edgePosAttr = edgesGeo.attributes.position;
        const edgeArr = edgePosAttr.array;
        for (let eIdx = 0; eIdx < edgePairs.length; eIdx += 1) {
          const [i, j] = edgePairs[eIdx];
          const o = eIdx * 6;
          edgeArr[o] = posArr[i * 3];
          edgeArr[o + 1] = posArr[i * 3 + 1];
          edgeArr[o + 2] = posArr[i * 3 + 2];
          edgeArr[o + 3] = posArr[j * 3];
          edgeArr[o + 4] = posArr[j * 3 + 1];
          edgeArr[o + 5] = posArr[j * 3 + 2];
        }
        edgePosAttr.needsUpdate = true;

        if (pulseCount > 0) {
          const pulseAttr = pulseGeo.attributes.position;
          const pArr = pulseAttr.array;
          for (let p = 0; p < pulseCount; p += 1) {
            const { pair, speed, phase } = pulseEdges[p];
            const [i, j] = pair;
            const t = (elapsedSec * speed + phase) % 1;
            pArr[p * 3] = posArr[i * 3] + (posArr[j * 3] - posArr[i * 3]) * t;
            pArr[p * 3 + 1] = posArr[i * 3 + 1] + (posArr[j * 3 + 1] - posArr[i * 3 + 1]) * t;
            pArr[p * 3 + 2] = posArr[i * 3 + 2] + (posArr[j * 3 + 2] - posArr[i * 3 + 2]) * t;
          }
          pulseAttr.needsUpdate = true;
        }

        renderer.render(scene, camera);
      };

      renderSingleFrame = () => {
        if (disposed || !renderer) return;
        updateSceneAtTime(1.8, false);
      };

      const animate = () => {
        if (disposed || reducedMotion || !isVisible || !isDocumentVisible) {
          rafId = null;
          return;
        }
        const elapsedSec = (performance.now() - startTime) * 0.001;
        updateSceneAtTime(elapsedSec, true);
        rafId = window.requestAnimationFrame(animate);
      };

      startLoop = () => {
        if (disposed || reducedMotion || rafId !== null) return;
        rafId = window.requestAnimationFrame(animate);
      };

      stopLoop = () => {
        if (rafId !== null) {
          window.cancelAnimationFrame(rafId);
          rafId = null;
        }
      };

      const handleResize = () => {
        if (disposed || !renderer || !container) return;
        const w = Math.max(container.clientWidth || window.innerWidth || 1, 1);
        const h = Math.max(container.clientHeight || window.innerHeight || 1, 1);
        camera.aspect = w / h;
        camera.updateProjectionMatrix();
        applyCameraFraming(w);
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 1.75));
        renderer.setSize(w, h, false);
        if (reducedMotion) {
          renderSingleFrame();
        }
      };

      if (typeof window.ResizeObserver === 'function') {
        resizeObserver = new window.ResizeObserver(handleResize);
        resizeObserver.observe(container);
      } else {
        window.addEventListener('resize', handleResize, { passive: true });
      }

      if (typeof window.IntersectionObserver === 'function') {
        intersectionObserver = new window.IntersectionObserver(
          (entries) => {
            isVisible = entries.some((entry) => entry.isIntersecting);
            if (isVisible && isDocumentVisible && !reducedMotion) {
              startLoop();
            } else {
              stopLoop();
            }
          },
          { threshold: 0.02 }
        );
        intersectionObserver.observe(container);
      }

      window.addEventListener('pointermove', handlePointerMove, { passive: true });
      window.addEventListener('pointerleave', handlePointerLeave, { passive: true });
      document.addEventListener('visibilitychange', handleVisibilityChange);

      if (typeof window.matchMedia === 'function') {
        mediaQuery = window.matchMedia('(prefers-reduced-motion: reduce)');
        if (typeof mediaQuery.addEventListener === 'function') {
          mediaQuery.addEventListener('change', handleReducedMotionChange);
        } else if (typeof mediaQuery.addListener === 'function') {
          mediaQuery.addListener(handleReducedMotionChange);
        }
      }

      setWebglReady(true);

      if (reducedMotion) {
        renderSingleFrame();
      } else {
        updateSceneAtTime(0.01, false);
        startLoop();
      }
    })();

    return () => {
      disposed = true;
      stopLoop?.();
      resizeObserver?.disconnect();
      intersectionObserver?.disconnect();
      window.removeEventListener('pointermove', handlePointerMove);
      window.removeEventListener('pointerleave', handlePointerLeave);
      document.removeEventListener('visibilitychange', handleVisibilityChange);
      if (mediaQuery) {
        if (typeof mediaQuery.removeEventListener === 'function') {
          mediaQuery.removeEventListener('change', handleReducedMotionChange);
        } else if (typeof mediaQuery.removeListener === 'function') {
          mediaQuery.removeListener(handleReducedMotionChange);
        }
      }
      disposables.forEach((item) => {
        try {
          item?.dispose?.();
        } catch {
          // Safe teardown
        }
      });
      if (renderer) {
        try {
          const domEl = renderer.domElement;
          renderer.dispose();
          if (domEl && domEl.parentNode) {
            domEl.parentNode.removeChild(domEl);
          }
        } catch {
          // Safe teardown
        }
      }
    };
  }, [variant]);

  return (
    <div
      className={`pointer-events-none select-none overflow-hidden ${className}`}
      aria-hidden="true"
    >
      {/* Pure-CSS Precision Observatory Fallback / Ambient Base */}
      <div
        className="absolute inset-0 transition-opacity duration-700"
        style={{
          opacity: webglReady ? 0.62 : 0.92,
          backgroundImage:
            variant === 'auth'
              ? 'radial-gradient(ellipse 65% 55% at 38% 48%, rgba(212, 242, 55, 0.11), transparent 66%), radial-gradient(ellipse 46% 42% at 80% 22%, rgba(224, 109, 83, 0.06), transparent 65%), radial-gradient(circle at 1px 1px, rgba(245, 244, 239, 0.06) 1px, transparent 0)'
              : 'radial-gradient(ellipse 68% 58% at 50% 18%, rgba(212, 242, 55, 0.12), transparent 66%), radial-gradient(ellipse 42% 38% at 84% 72%, rgba(224, 109, 83, 0.06), transparent 65%), radial-gradient(circle at 1px 1px, rgba(245, 244, 239, 0.055) 1px, transparent 0)',
          backgroundSize: '100% 100%, 100% 100%, 26px 26px',
        }}
      />

      {/* WebGL Mount Layer */}
      <div
        ref={containerRef}
        className={`absolute inset-0 transition-opacity duration-500 ${
          webglReady ? 'opacity-100' : 'opacity-0'
        }`}
      />
    </div>
  );
}
