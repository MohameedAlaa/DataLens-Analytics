// Tree-shakeable subset of Three.js primitives used by DataConstellationCanvas.
// Loaded dynamically so Node unit tests never evaluate WebGL modules and Vite
// bundles only the exact classes needed for the 3D vector-space lattice.
export {
  AdditiveBlending,
  BufferAttribute,
  BufferGeometry,
  CanvasTexture,
  Color,
  DoubleSide,
  EdgesGeometry,
  FogExp2,
  Group,
  LineBasicMaterial,
  LineLoop,
  LineSegments,
  Mesh,
  MeshBasicMaterial,
  OctahedronGeometry,
  PerspectiveCamera,
  Points,
  PointsMaterial,
  Scene,
  Vector3,
  WebGLRenderer,
} from 'three';
