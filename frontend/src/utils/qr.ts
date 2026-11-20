/** Minimal ISO/IEC 18004 QR Code (Versions 1–5, EC Level L, Byte mode) generator -> boolean[][] matrix. */

const VERSIONS = [
  { ver: 1, size: 21, dataBytes: 19, ecBytes: 7, align: [] as number[] },
  { ver: 2, size: 25, dataBytes: 34, ecBytes: 10, align: [18] },
  { ver: 3, size: 29, dataBytes: 55, ecBytes: 15, align: [22] },
  { ver: 4, size: 33, dataBytes: 80, ecBytes: 20, align: [26] },
  { ver: 5, size: 37, dataBytes: 108, ecBytes: 26, align: [30] },
];

const GF_EXP = new Uint8Array(512);
const GF_LOG = new Uint8Array(256);
(() => {
  let x = 1;
  for (let i = 0; i < 255; i++) {
    GF_EXP[i] = x;
    GF_LOG[x] = i;
    x <<= 1;
    if (x & 0x100) x ^= 0x11d;
  }
  for (let i = 255; i < 512; i++) GF_EXP[i] = GF_EXP[i - 255];
})();

function gfMul(a: number, b: number): number {
  if (a === 0 || b === 0) return 0;
  return GF_EXP[GF_LOG[a] + GF_LOG[b]];
}

function rsGenerator(degree: number): Uint8Array {
  let poly = new Uint8Array([1]);
  for (let i = 0; i < degree; i++) {
    const next = new Uint8Array(poly.length + 1);
    const root = GF_EXP[i];
    for (let j = 0; j < poly.length; j++) {
      next[j] ^= poly[j];
      next[j + 1] ^= gfMul(poly[j], root);
    }
    poly = next;
  }
  return poly;
}

function rsRemainder(data: Uint8Array, ecCount: number): Uint8Array {
  const gen = rsGenerator(ecCount);
  const work = new Uint8Array(data.length + ecCount);
  work.set(data);
  for (let i = 0; i < data.length; i++) {
    const factor = work[i];
    if (factor !== 0) {
      for (let j = 0; j < gen.length; j++) {
        work[i + j] ^= gfMul(gen[j], factor);
      }
    }
  }
  return work.slice(data.length);
}

function encodeFormatBits(mask: number): number {
  const data = (0b01 << 3) | mask; // EC Level L = 01
  let rem = data << 10;
  for (let i = 14; i >= 10; i--) {
    if ((rem >> i) & 1) rem ^= 0x537 << (i - 10);
  }
  return ((data << 10) | rem) ^ 0x5412;
}

function buildDataCodewords(bytes: Uint8Array, dataLen: number): Uint8Array {
  const bits: number[] = [];
  const pushBits = (val: number, len: number) => {
    for (let i = len - 1; i >= 0; i--) bits.push((val >> i) & 1);
  };
  pushBits(0b0100, 4); // Byte mode
  pushBits(bytes.length, 8);
  for (const b of bytes) pushBits(b, 8);
  const maxBits = dataLen * 8;
  pushBits(0, Math.min(4, maxBits - bits.length));
  while (bits.length % 8 !== 0) bits.push(0);
  const out = new Uint8Array(dataLen);
  for (let i = 0; i < bits.length / 8; i++) {
    let val = 0;
    for (let b = 0; b < 8; b++) val = (val << 1) | bits[i * 8 + b];
    out[i] = val;
  }
  let padIdx = bits.length / 8;
  for (let toggle = 0; padIdx < dataLen; padIdx++, toggle ^= 1) {
    out[padIdx] = toggle ? 0x11 : 0xec;
  }
  return out;
}

function maskCond(mask: number, r: number, c: number): boolean {
  switch (mask) {
    case 0: return (r + c) % 2 === 0;
    case 1: return r % 2 === 0;
    case 2: return c % 3 === 0;
    case 3: return (r + c) % 3 === 0;
    case 4: return (Math.floor(r / 2) + Math.floor(c / 3)) % 2 === 0;
    case 5: return ((r * c) % 2) + ((r * c) % 3) === 0;
    case 6: return (((r * c) % 2) + ((r * c) % 3)) % 2 === 0;
    default: return (((r + c) % 2) + ((r * c) % 3)) % 2 === 0;
  }
}

export function generateQrMatrix(text: string): boolean[][] | null {
  const raw = new TextEncoder().encode(text);
  const spec = VERSIONS.find((v) => raw.length <= v.dataBytes - 2);
  if (!spec) return null;

  const data = buildDataCodewords(raw, spec.dataBytes);
  const ec = rsRemainder(data, spec.ecBytes);
  const full = new Uint8Array(data.length + ec.length);
  full.set(data);
  full.set(ec, data.length);

  const n = spec.size;
  const base: number[][] = Array.from({ length: n }, () => Array(n).fill(-1));
  const reserved: boolean[][] = Array.from({ length: n }, () => Array(n).fill(false));

  const setMod = (r: number, c: number, dark: boolean) => {
    if (r >= 0 && r < n && c >= 0 && c < n) {
      base[r][c] = dark ? 1 : 0;
      reserved[r][c] = true;
    }
  };

  const drawFinder = (r0: number, c0: number) => {
    for (let r = -1; r <= 7; r++) {
      for (let c = -1; c <= 7; c++) {
        const rr = r0 + r;
        const cc = c0 + c;
        if (rr < 0 || rr >= n || cc < 0 || cc >= n) continue;
        const border = r === -1 || r === 7 || c === -1 || c === 7;
        const ring = r === 0 || r === 6 || c === 0 || c === 6;
        const center = r >= 2 && r <= 4 && c >= 2 && c <= 4;
        setMod(rr, cc, !border && (ring || center));
      }
    }
  };

  drawFinder(0, 0);
  drawFinder(0, n - 7);
  drawFinder(n - 7, 0);

  for (const pos of spec.align) {
    for (let r = -2; r <= 2; r++) {
      for (let c = -2; c <= 2; c++) {
        const dark = Math.max(Math.abs(r), Math.abs(c)) !== 1;
        setMod(pos + r, pos + c, dark);
      }
    }
  }

  for (let i = 8; i < n - 8; i++) {
    setMod(6, i, i % 2 === 0);
    setMod(i, 6, i % 2 === 0);
  }
  setMod(n - 8, 8, true);

  // Reserve format info zones
  for (let i = 0; i < 9; i++) {
    if (!reserved[8][i]) reserved[8][i] = true;
    if (!reserved[i][8]) reserved[i][8] = true;
  }
  for (let i = n - 8; i < n; i++) {
    reserved[8][i] = true;
    reserved[i][8] = true;
  }

  // Place data bits zigzag
  let bitIdx = 0;
  const totalBits = full.length * 8;
  for (let right = n - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let step = 0; step < n; step++) {
      const upward = ((n - 1 - (right > 6 ? right - 1 : right)) >> 1) % 2 === 0;
      const r = upward ? n - 1 - step : step;
      for (const dc of [0, -1]) {
        const c = right + dc;
        if (reserved[r][c]) continue;
        let bit = 0;
        if (bitIdx < totalBits) {
          bit = (full[bitIdx >> 3] >> (7 - (bitIdx & 7))) & 1;
          bitIdx++;
        }
        base[r][c] = bit;
      }
    }
  }

  // Evaluate best mask (0..7)
  let bestScore = Infinity;
  let bestGrid: boolean[][] = [];
  for (let mask = 0; mask < 8; mask++) {
    const grid = base.map((row, r) =>
      row.map((val, c) => (reserved[r][c] ? val === 1 : (val === 1) !== maskCond(mask, r, c))),
    );
    const fmt = encodeFormatBits(mask);
    for (let i = 0; i < 15; i++) {
      const dark = Boolean((fmt >> i) & 1);
      if (i < 6) grid[i][8] = dark;
      else if (i < 8) grid[i + 1][8] = dark;
      else grid[n - 15 + i][8] = dark;

      if (i < 8) grid[8][n - 1 - i] = dark;
      else if (i < 9) grid[8][7] = dark;
      else grid[8][14 - i] = dark;
    }

    let score = 0;
    for (let r = 0; r < n; r++) {
      let run = 1;
      for (let c = 1; c < n; c++) {
        if (grid[r][c] === grid[r][c - 1]) run++;
        else {
          if (run >= 5) score += run - 2;
          run = 1;
        }
      }
      if (run >= 5) score += run - 2;
    }
    for (let c = 0; c < n; c++) {
      let run = 1;
      for (let r = 1; r < n; r++) {
        if (grid[r][c] === grid[r - 1][c]) run++;
        else {
          if (run >= 5) score += run - 2;
          run = 1;
        }
      }
      if (run >= 5) score += run - 2;
    }
    if (score < bestScore) {
      bestScore = score;
      bestGrid = grid;
    }
  }

  return bestGrid;
}
