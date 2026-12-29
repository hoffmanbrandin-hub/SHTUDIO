// Studio's icon set: small line icons on a 24-px grid, drawn in the current text colour.
// In the page: <i data-icon="pen"></i> is filled in by fillIcons(). In code: ICON.pen is the <svg> markup.
const P = {
  liquify: '<path d="M4 15c2.5-4 5-4 7.5 0s5 4 8.5-1"/><path d="M4 9c2.5-4 5-4 7.5 0s5 4 8.5-1"/><circle cx="12" cy="12" r="9.5" stroke-dasharray="2 2.5"/>',
  flip: '<rect x="5" y="4" width="12" height="15" rx="1.2"/><path d="M8 4V2.5h11a1 1 0 0 1 1 1V17h-3"/><path d="M8 12c1.5-2 3-2 4.5 0s2 2 2.5 1"/>',
  camera: '<rect x="3" y="7" width="13" height="10" rx="1.5"/><path d="M16 10.5l5-3v9l-5-3"/>',
  select: '<path d="M6 3.5 18.5 12l-5.6 1.3 3.2 6.2-2.4 1.2-3.2-6.2L6 18.6z" fill="currentColor" stroke="none"/>',
  pen: '<path d="M4 20l1.2-4.6L15.6 5a2.1 2.1 0 0 1 3 3L8.2 18.4z"/><path d="M13.8 6.8l3 3"/>',
  text: '<path d="M5 6V4.5h14V6M12 4.5v15M9 19.5h6"/>',
  track:
    '<circle cx="12" cy="12" r="6.5"/><circle cx="12" cy="12" r="1.6" fill="currentColor"/><path d="M12 2.5v4M12 17.5v4M2.5 12h4M17.5 12h4"/>',
  image: '<rect x="3.5" y="5" width="17" height="14" rx="1.5"/><circle cx="9" cy="10" r="1.6"/><path d="M4 17.5l5-4.5 3.5 3 3-2.5 4 3.5"/>',
  hand: '<path d="M8 12.5V6.2a1.4 1.4 0 0 1 2.8 0V11m0-5.8V4.6a1.4 1.4 0 0 1 2.8 0V11m0-5a1.4 1.4 0 0 1 2.8 0V11m0-3.2a1.4 1.4 0 0 1 2.8 0v6.4c0 3.8-2.7 6.3-6.2 6.3-2.5 0-4-1-5.4-3L4.6 13.8a1.5 1.5 0 0 1 2.3-1.9L8 13"/>',
  undo: '<path d="M9 7 4.5 11 9 15"/><path d="M5 11h9.5a5 5 0 0 1 0 10H12"/>',
  redo: '<path d="M15 7l4.5 4-4.5 4"/><path d="M19 11H9.5a5 5 0 0 0 0 10H12"/>',
  save: '<path d="M5 4h11l3 3v13H5z"/><path d="M8 4v5h7V4M8 20v-6h8v6"/>',
  history: '<path d="M4.5 12a7.5 7.5 0 1 0 2.2-5.3"/><path d="M4 4v4h4"/><path d="M12 8v4.5l3 2"/>',
  export: '<path d="M12 15V3.5M7.5 8 12 3.5 16.5 8"/><path d="M5 13v7h14v-7"/>',
  send: '<path d="M4 12h13M12.5 6.5 18 12l-5.5 5.5"/><path d="M20.5 5v14"/>',
  render: '<rect x="3.5" y="5.5" width="17" height="13" rx="1.5"/><path d="M10 9.2v5.6l4.8-2.8z" fill="currentColor"/>',
  font: '<path d="M4 19 9.5 5h1L16 19M6.3 14h7.4"/><path d="M17 11.5c.5-.8 1.3-1.2 2.2-1.2 1.4 0 2.3.9 2.3 2.4V19m0-3.5c-.4-1-1.5-1.5-2.6-1.5-1.4 0-2.5.8-2.5 2.2S17.5 19 19 19c1.2 0 2.1-.6 2.5-1.6"/>',
  start: '<path d="M6 5v14" /><path d="M19 5.5v13L9 12z" fill="currentColor"/>',
  back: '<path d="M16.5 5.5v13L6.5 12z" fill="currentColor"/>',
  play: '<path d="M7.5 4.8v14.4L19.5 12z" fill="currentColor"/>',
  pause: '<rect x="6.5" y="5" width="3.8" height="14" rx=".6" fill="currentColor" stroke="none"/><rect x="13.7" y="5" width="3.8" height="14" rx=".6" fill="currentColor" stroke="none"/>',
  fwd: '<path d="M7.5 5.5v13l10-6.5z" fill="currentColor"/>',
  end: '<path d="M18 5v14"/><path d="M5 5.5v13L15 12z" fill="currentColor"/>',
  footage: '<rect x="3.5" y="5" width="17" height="14" rx="1.5"/><path d="M3.5 9h17M3.5 15h17M7.5 5v4M12 5v4M16.5 5v4M7.5 15v4M12 15v4M16.5 15v4"/>',
  loop: '<path d="M17 4.5 20 7.5l-3 3"/><path d="M4 11.5V10a2.5 2.5 0 0 1 2.5-2.5H20M7 19.5 4 16.5l3-3"/><path d="M20 12.5V14a2.5 2.5 0 0 1-2.5 2.5H4"/>',
  ghost: '<path d="M6 20V11a6 6 0 0 1 12 0v9l-2-1.6-2 1.6-2-1.6-2 1.6-2-1.6z" stroke-dasharray="2.2 2"/>',
  onion: '<rect x="3.5" y="7.5" width="10" height="10" rx="1" opacity=".45"/><rect x="7" y="5.5" width="10" height="10" rx="1" opacity=".7"/><rect x="10.5" y="3.5" width="10" height="10" rx="1"/>',
  fit: '<path d="M4 9V4h5M15 4h5v5M20 15v5h-5M9 20H4v-5"/>',
  eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="3"/>',
  lock: '<rect x="5" y="10.5" width="14" height="9.5" rx="1.5"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/>',
  matte: '<circle cx="12" cy="12" r="8"/><path d="M12 4a8 8 0 0 1 0 16z" fill="currentColor"/>',
  music: '<path d="M9 18V6l10-2v12"/><circle cx="6.5" cy="18" r="2.5"/><circle cx="16.5" cy="16" r="2.5"/>',
  sound: '<path d="M4 9.5h3.5L12 5.5v13l-4.5-4H4z"/><path d="M15.5 9a4.5 4.5 0 0 1 0 6M18 6.5a8 8 0 0 1 0 11"/>',
  close: '<path d="M6 6l12 12M18 6 6 18"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  minus: '<path d="M5 12h14"/>',
  up: '<path d="M6 15l6-6 6 6"/>',
  down: '<path d="M6 9l6 6 6-6"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="1.5"/><path d="M16 8V5.5A1.5 1.5 0 0 0 14.5 4h-9A1.5 1.5 0 0 0 4 5.5v9A1.5 1.5 0 0 0 5.5 16H8"/>',
  trash: '<path d="M4.5 7h15M10 7V4.5h4V7M6.5 7l1 13h9l1-13M10.2 11v5.5M13.8 11v5.5"/>',
  folder: '<path d="M3.5 6.5A1.5 1.5 0 0 1 5 5h4.5l2 2.5H19a1.5 1.5 0 0 1 1.5 1.5v8.5A1.5 1.5 0 0 1 19 19H5a1.5 1.5 0 0 1-1.5-1.5z"/>',
  keyboard: '<rect x="2.5" y="6" width="19" height="12" rx="1.5"/><path d="M6 10h1M9.5 10h1M13 10h1M16.5 10h1M6 13.5h1M17 13.5h1M9 14h6"/>',
  chevron: '<path d="M9 6l6 6-6 6"/>',
  record: '<circle cx="12" cy="12" r="5.5" fill="currentColor" stroke="none"/><circle cx="12" cy="12" r="8.5"/>',
  curve: '<path d="M4 20C10 20 9 4 20 4"/><circle cx="4" cy="20" r="1.4" fill="currentColor"/><circle cx="20" cy="4" r="1.4" fill="currentColor"/><path d="M4 20 9 14M20 4l-6 2" stroke-dasharray="1.5 1.5"/>',
  shape: '<rect x="3.5" y="9" width="10" height="10.5" rx="1"/><circle cx="15.5" cy="8.5" r="5"/>',
  line: '<path d="M4 18 10 8l5 7 5-9"/><circle cx="4" cy="18" r="1.6" fill="currentColor"/><circle cx="10" cy="8" r="1.6" fill="currentColor"/><circle cx="15" cy="15" r="1.6" fill="currentColor"/><circle cx="20" cy="6" r="1.6" fill="currentColor"/>',
  direct: '<path d="M13 11.6a4.6 4.6 0 1 0-6.6-4.3" stroke-width="2"/><path d="M3.4 5.9 6.3 8.6 9 5.9z" fill="currentColor" stroke-width="1"/><path d="M11 12.4a4.6 4.6 0 1 0 6.6 4.3" stroke-width="2"/><path d="M20.6 18.1 17.7 15.4 15 18.1z" fill="currentColor" stroke-width="1"/>',
  home: '<path d="M4 11 12 4.5l8 6.5M6.5 9.5V19.5h11V9.5"/>',
};

export const ICON = Object.fromEntries(
  Object.entries(P).map(([k, d]) => [
    k,
    `<svg class="ic" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`,
  ]),
);

export function fillIcons(root = document) {
  root.querySelectorAll("i[data-icon]").forEach((i) => (i.innerHTML = ICON[i.dataset.icon] || ""));
}
