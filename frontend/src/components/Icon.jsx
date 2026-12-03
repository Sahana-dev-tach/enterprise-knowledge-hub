// Simple line icons drawn with SVG, so no icon library is needed.

const PATHS = {
  home: ['M3 11l9-8 9 8', 'M5 10v10h5v-6h4v6h5V10'],
  document: ['M7 3h7l5 5v13H7z', 'M14 3v5h5'],
  chat: ['M4 5h16v11H9l-5 4z', 'M8 9h8', 'M8 12h5'],
  users: ['M3 20c0-3.3 2.7-6 6-6s6 2.7 6 6', 'M16 14.6c2.8.3 5 2.6 5 5.4'],
  user: ['M4 21c0-4.4 3.6-8 8-8s8 3.6 8 8'],
  logout: ['M14 4h5v16h-5', 'M10 8l-4 4 4 4', 'M6 12h10'],
  upload: ['M12 15V4', 'M7 9l5-5 5 5', 'M4 15v5h16v-5'],
  trash: ['M4 7h16', 'M9 7V4h6v3', 'M6 7l1 13h10l1-13', 'M10 11v6', 'M14 11v6'],
  download: ['M12 4v11', 'M7 10l5 5 5-5', 'M4 20h16'],
  paperclip: ['M20 11.5l-8.2 8.2a5 5 0 01-7.1-7.1l8.5-8.5a3.3 3.3 0 014.7 4.7l-8.5 8.5a1.7 1.7 0 01-2.4-2.4L15 7'],
  send: ['M4 12l16-8-6 16-3-7z', 'M11 13l9-9'],
  x: ['M6 6l12 12', 'M18 6L6 18'],
  check: ['M5 12.5l4.5 4.5L19 7'],
  alert: ['M12 8v5', 'M12 16.5v.5'],
  search: ['M20 20l-4.6-4.6'],
  plus: ['M12 5v14', 'M5 12h14'],
  menu: ['M4 6h16', 'M4 12h16', 'M4 18h16'],
  refresh: ['M20 12a8 8 0 11-2.4-5.7', 'M20 4v5h-5'],
  shield: ['M12 3l8 3v6c0 5-3.4 8.2-8 9-4.6-.8-8-4-8-9V6z', 'M9 12l2 2 4-4'],
  sparkles: ['M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8z', 'M19 16l.7 1.8 1.8.7-1.8.7L19 21l-.7-1.8-1.8-.7 1.8-.7z'],
  swap: ['M4 9h14l-4-4', 'M20 15H6l4 4'],
  chevronRight: ['M9 6l6 6-6 6'],
  chevronDown: ['M6 9l6 6 6-6'],
  clock: ['M12 7v5l3 2'],
  layers: ['M12 3l9 5-9 5-9-5z', 'M3 13l9 5 9-5']
}

// Icons that also need a circle.
const CIRCLES = {
  users: [{ cx: 9, cy: 8, r: 3.2 }, { cx: 17, cy: 9, r: 2.5 }],
  user: [{ cx: 12, cy: 8, r: 4 }],
  alert: [{ cx: 12, cy: 12, r: 9 }],
  search: [{ cx: 11, cy: 11, r: 6 }],
  clock: [{ cx: 12, cy: 12, r: 9 }]
}

export default function Icon({ name, className = 'h-5 w-5', strokeWidth = 1.8 }) {
  return (
    <svg
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth={strokeWidth}
      strokeLinecap="round"
      strokeLinejoin="round"
      className={className}
      aria-hidden="true"
    >
      {(CIRCLES[name] || []).map((circle, index) => (
        <circle key={index} {...circle} />
      ))}
      {(PATHS[name] || []).map((d, index) => (
        <path key={index} d={d} />
      ))}
    </svg>
  )
}
