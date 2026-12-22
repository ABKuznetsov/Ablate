"""Shared interface artwork in a 24-unit coordinate system."""
PATHS = {
  'compare':'M3 4v16h18M5 14l4-7 5 7 6-10M5 18l5-4 4 3 6-6',
  'settings':'M9 4 10 2h4l1 2 2 1 2-.4 2 3.5-1.6 1.8v4.2l1.6 1.8-2 3.5-2-.4-2 1-1 2h-4l-1-2-2-1-2 .4-2-3.5 1.6-1.8V9.9L3 8.1l2-3.5L7 5ZM16 12a4 4 0 1 1-8 0 4 4 0 1 1 8 0Z',
  'panels':'M2 4h20v16H2ZM8 4v16M16 4v16M10 12h4m-3-2-2 2 2 2m2-4 2 2-2 2',
  'periodic':'M2 4h4v6h12V4h4v15H2zM2 14h20M6 10v9M10 10v9M14 10v9M18 10v9M7 22h12',
  'plugins':'M4 5h5a3 3 0 1 1 6 0h4v5a3 3 0 1 1 0 6v5h-5a3 3 0 1 0-6 0H4v-5a3 3 0 1 0 0-6Z',
  'hide_left':'M3 4h18v16H3ZM9 4v16m7-11-3 3 3 3',
  'show_left':'M3 4h18v16H3ZM9 4v16m4-11 3 3-3 3',
  'undo':'M9 5 3 11l6 6M3 11h11a6 6 0 0 1 6 6v2',
  'redo':'m15 5 6 6-6 6m6-6H10a6 6 0 0 0-6 6v2',
  'save':'M5 3h12l4 4v13a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V5q0-2 2-2ZM8 3v6h8V3M7 21v-8h10v8',
  'upload':'M4 15v4q0 2 2 2h12q2 0 2-2v-4M12 16V3m-5 5 5-5 5 5',
  'download':'M4 16v3q0 2 2 2h12q2 0 2-2v-3M12 3v13m-5-5 5 5 5-5',
  'image':'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 17l5-5 4 4 4-5 5 5M11 8a1.5 1.5 0 1 1-3 0 1.5 1.5 0 0 1 3 0Z',
  'folder':'M4 5h6l2 3h8q2 0 2 2v8q0 2-2 2H4q-2 0-2-2V7q0-2 2-2ZM2 10h20',
  'down':'m6 9 6 6 6-6', 'right':'m9 6 6 6-6 6', 'left':'m15 6-6 6 6 6',
  'plus':'M5 12h14M12 5v14', 'minus':'M5 12h14', 'close':'M6 6l12 12M6 18 18 6',
  'keyboard':'M4 5h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V7q0-2 2-2ZM5 9h.4M9.5 9h.4M14 9h.4M18.5 9h.4M5 12h.4M9.5 12h.4M14 12h.4M18.5 12h.4M8 15.5h8',
  'search':'M18 10a7.5 7.5 0 1 1-15 0 7.5 7.5 0 1 1 15 0ZM16 16l5 5',
  'edit':'m4 15-1 6 6-1L21 8q1-1 0-2l-3-3q-1-1-2 0ZM14 5l5 5',
  'help':'M22 12a10 10 0 1 1-20 0 10 10 0 1 1 20 0ZM9 9a3 3 0 1 1 5 2.2Q12 12 12 14M12 17v.2',
  'cal':'M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0ZM18 17a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z',
  'spot':'M20 12a8 8 0 1 1-16 0 8 8 0 1 1 16 0ZM12 2v5M12 17v5M2 12h5m10 0h5M12 12v.1',
  'profile':'M3 4v16h18M6 14l4-5 4 3 6-7',
  'signal':'M2 13h4l3-10 5 18 3-12 2 4h3',
  'timeline':'M2 19h20M2 15h1V6h4v9h3V3h4v12h3V8h4v7h1',
  'fft':'M3 18v-3m4 3V9m5 9V3m5 15V8m4 10v-4',
  'ref':'m12 2 9 5v10l-9 5-9-5V7ZM3 7l9 5 9-5M12 12v10',
  'fit':'M4 9V4h5m6 0h5v5M4 15v5h5m6 0h5v-5',
  'reset':'M3 11a9 9 0 1 1 2 7M3 5v6h6',
  'check':'m4 12 5 5L20 6',
  'pending':'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2',
  'warning':'M12 3 2 20h20ZM12 9v5M12 17v.2',
  'error':'M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9l6 6m0-6-6 6',
  'laser':'M12 2v5m0 10v5M2 12h5m10 0h5M5 5l3 3m8 8 3 3M5 19l3-3m8-8 3-3M12 12v.1',
  'speed':'M3 18a10 10 0 1 1 18 0ZM12 14l4-6M13 14a1 1 0 1 1-2 0 1 1 0 1 1 2 0Z',
  'table':'M5 3h14q2 0 2 2v14q0 2-2 2H5q-2 0-2-2V5q0-2 2-2ZM3 9h18M3 15h18M10 9v12',
  'auto':'m4 20 12-12 2 2L6 22ZM7 3v6M4 6h6m9-4v4m-2-2h4m-3 11v6m-3-3h6',
  'trash':'M3 6h18M6 6l1 15h10l1-15M9 6V3h6v3m-5 4v7m4-7v7',
  'copy':'M8 8h13v13H8ZM4 16H3V3h13v1'
}


def svg(name, color):
    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24">
    <path d="{PATHS[name]}" stroke="{color}" stroke-width="1.85" fill="none"
    stroke-linejoin="round" stroke-linecap="round"/></svg>"""

