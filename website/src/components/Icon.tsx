import type { ReactNode } from "react";

const shapes = {
	vault: (
		<>
			<rect x="3.5" y="4.5" width="17" height="15" rx="3" />
			<path d="m8 9 3 3-3 3m6 0h3" />
		</>
	),
	download: (
		<>
			<path d="M12 3v12m-4-4 4 4 4-4M5 15v4a1 1 0 0 0 1 1h12a1 1 0 0 0 1-1v-4" />
		</>
	),
	down: <path d="M12 5v14m-5-5 5 5 5-5" />,
	right: <path d="M5 12h14m-5-5 5 5-5 5" />,
	external: <path d="M7 17 17 7M7 7h10v10" />,
	chevron: <path d="m6 9 6 6 6-6" />,
	menu: <path d="M4 8h16M4 16h16" />,
	close: <path d="m6 6 12 12M18 6 6 18" />,
	monitor: (
		<>
			<rect x="3" y="4" width="18" height="13" rx="2" />
			<path d="M8 21h8m-4-4v4" />
		</>
	),
	windows: (
		<path
			d="M3 3h8v8H3zm10 0h8v8h-8zM3 13h8v8H3zm10 0h8v8h-8z"
			fill="currentColor"
			stroke="none"
		/>
	),
	server: (
		<>
			<rect x="3" y="4" width="18" height="7" rx="2" />
			<rect x="3" y="13" width="18" height="7" rx="2" />
			<path d="M7 7.5h.01M7 16.5h.01M12 7.5h5M12 16.5h5" />
		</>
	),
	search: (
		<>
			<circle cx="10.5" cy="10.5" r="5.5" />
			<path d="m15 15 4 4" />
		</>
	),
	terminal: (
		<>
			<rect x="3" y="4" width="18" height="16" rx="2.5" />
			<path d="m7.5 9 3 3-3 3m6.5 0h3" />
		</>
	),
	star: (
		<path d="m12 3 2.7 5.7 6.3.8-4.6 4.5 1.1 6-5.5-2.9L6.5 20l1.1-6L3 9.5l6.3-.8L12 3Z" />
	),
	folder: (
		<path d="M3 7a2 2 0 0 1 2-2h4.4l2 2H19a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7Z" />
	),
	file: (
		<>
			<path d="M13 3H6a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V10Z" />
			<path d="M13 3v7h7M8 14h8m-8 3h5" />
		</>
	),
	forward: <path d="M3 8h17m-4-4 4 4-4 4m5 4H4m4-4-4 4 4 4" />,
	shield: (
		<>
			<path d="M12 2.5 21 6v5c0 5.4-3.6 8.2-9 10.5C6.6 19.2 3 16.4 3 11V6l9-3.5Z" />
			<path d="m8.5 12 2.2 2.2 4.8-4.8" />
		</>
	),
	lock: (
		<>
			<rect x="5" y="10" width="14" height="11" rx="2" />
			<path d="M8 10V7a4 4 0 1 1 8 0v3m-4 4v3" />
		</>
	),
	key: (
		<>
			<circle cx="8" cy="9" r="4.5" />
			<path d="m11.2 12.2 8 8m-1.3-4.6-2 2m-.2-4.3-2 2" />
		</>
	),
	home: (
		<>
			<path d="m3 10 9-7 9 7M5 9v11h14V9M10 20v-6h4v6" />
		</>
	),
	settings: (
		<>
			<circle cx="12" cy="12" r="3" />
			<path d="M9.5 4.5 11 3h2l1.5 1.5 2 .8 2.1-.1 1.4 1.4-.1 2.1.8 2 1.4 1.3v2l-1.5 1.5-.8 2 .1 2.1-1.4 1.4-2.1-.1-2 .8L13 21h-2l-1.5-1.5-2-.8-2.1.1L4 17.4l.1-2.1-.8-2L2 12v-2l1.5-1.5.8-2-.1-2.1L5.6 3l2.1.1Z" />
		</>
	),
	plus: <path d="M12 5v14M5 12h14" />,
	minimize: <path d="M6 12h12" />,
	maximize: <rect x="6" y="6" width="12" height="12" rx="1" />,
	check: <path d="m5 12 4 4L19 6" />,
	play: <path d="m9 5 11 7-11 7V5Z" />,
	pause: <path d="M9 5v14m6-14v14" />,
	bolt: <path d="m13 2-9 12h7l-1 8 10-12h-7l1-8Z" />,
} satisfies Record<string, ReactNode>;

export type IconName = keyof typeof shapes;

export function Icon({ name }: { name: IconName }) {
	return (
		<svg
			className="icon"
			viewBox="0 0 24 24"
			fill="none"
			stroke="currentColor"
			strokeWidth="1.7"
			strokeLinecap="round"
			strokeLinejoin="round"
			aria-hidden="true"
		>
			{shapes[name]}
		</svg>
	);
}
