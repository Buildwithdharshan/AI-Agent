import { useEffect, useRef, useState } from 'react';
import * as THREE from 'three';

/**
 * Lightweight, optimized Three.js interactive 3D AI Orb.
 * - Uses low-poly icosahedron wireframe + subtle orbital particle ring
 * - Reacts smoothly to mouse position & active/thinking state
 * - Falls back cleanly to a pure CSS gradient orb if WebGL is unavailable
 */
export function AIOrb3D({ size = 140, active = false, className = '' }) {
  const containerRef = useRef(null);
  const [fallback, setFallback] = useState(false);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    let renderer;
    try {
      renderer = new THREE.WebGLRenderer({ alpha: true, antialias: true, powerPreference: 'low-power' });
    } catch {
      setFallback(true);
      return;
    }

    renderer.setSize(size, size);
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    container.appendChild(renderer.domElement);

    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera(45, 1, 0.1, 100);
    camera.position.z = 3.2;

    const group = new THREE.Group();
    scene.add(group);

    // Core glowing icosahedron wireframe (Nexora AI cyan / violet palette)
    const icoGeo = new THREE.IcosahedronGeometry(0.92, 2);
    const wireMat = new THREE.MeshBasicMaterial({
      color: active ? 0x01e5d4 : 0x5886c1,
      wireframe: true,
      transparent: true,
      opacity: 0.78,
    });
    const wireMesh = new THREE.Mesh(icoGeo, wireMat);
    group.add(wireMesh);

    // Inner translucent core
    const coreGeo = new THREE.SphereGeometry(0.62, 24, 24);
    const coreMat = new THREE.MeshBasicMaterial({
      color: active ? 0x01e5d4 : 0x774dc9,
      transparent: true,
      opacity: 0.34,
    });
    const coreMesh = new THREE.Mesh(coreGeo, coreMat);
    group.add(coreMesh);

    // Orbital particle ring (lightweight 90 points)
    const count = 90;
    const positions = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      const angle = (i / count) * Math.PI * 2;
      const radius = 1.25 + Math.sin(i * 3.1) * 0.08;
      positions[i * 3] = Math.cos(angle) * radius;
      positions[i * 3 + 1] = Math.sin(angle * 2) * 0.18;
      positions[i * 3 + 2] = Math.sin(angle) * radius;
    }
    const ringGeo = new THREE.BufferGeometry();
    ringGeo.setAttribute('position', new THREE.BufferAttribute(positions, 3));
    const ringMat = new THREE.PointsMaterial({
      color: active ? 0x01e5d4 : 0x9061f9,
      size: 0.055,
      transparent: true,
      opacity: 0.9,
    });
    const ring = new THREE.Points(ringGeo, ringMat);
    ring.rotation.x = 0.45;
    group.add(ring);

    let targetX = 0;
    let targetY = 0;
    const onMove = (e) => {
      const rect = container.getBoundingClientRect();
      targetY = ((e.clientX - rect.left) / rect.width - 0.5) * 0.9;
      targetX = ((e.clientY - rect.top) / rect.height - 0.5) * 0.9;
    };
    window.addEventListener('mousemove', onMove, { passive: true });

    let frameId;
    const clock = new THREE.Clock();
    const animate = () => {
      frameId = requestAnimationFrame(animate);
      const t = clock.getElapsedTime();
      const speed = active ? 1.45 : 0.45;
      wireMesh.rotation.y += 0.008 * speed;
      wireMesh.rotation.x += 0.003 * speed;
      ring.rotation.y -= 0.011 * speed;
      group.rotation.x += (targetX - group.rotation.x) * 0.04;
      group.rotation.y += (targetY - group.rotation.y) * 0.04;
      const pulse = 1 + Math.sin(t * (active ? 4.5 : 2.0)) * 0.045;
      coreMesh.scale.setScalar(pulse);
      renderer.render(scene, camera);
    };
    animate();

    return () => {
      cancelAnimationFrame(frameId);
      window.removeEventListener('mousemove', onMove);
      icoGeo.dispose();
      wireMat.dispose();
      coreGeo.dispose();
      coreMat.dispose();
      ringGeo.dispose();
      ringMat.dispose();
      renderer.dispose();
      if (renderer.domElement.parentNode === container) {
        container.removeChild(renderer.domElement);
      }
    };
  }, [size, active]);

  if (fallback) {
    return (
      <div
        className={`rounded-full bg-gradient-to-br from-indigo-500 via-violet-500 to-cyan-400 shadow-lg shadow-indigo-500/30 animate-pulse-soft ${className}`}
        style={{ width: size, height: size }}
      />
    );
  }

  return (
    <div
      ref={containerRef}
      style={{ width: size, height: size }}
      className={`relative flex items-center justify-center select-none ${className}`}
      aria-hidden="true"
    >
      <div className="pointer-events-none absolute inset-4 rounded-full bg-indigo-500/20 blur-2xl" />
    </div>
  );
}
