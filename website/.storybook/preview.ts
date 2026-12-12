import type { Preview } from "@storybook/react-vite";
import "../src/styles/site.css";
import "../src/styles/artwork.css";
import "../src/styles/motion.css";

const preview: Preview = {
	parameters: {
		layout: "fullscreen",
		a11y: { test: "error" },
	},
};
export default preview;
