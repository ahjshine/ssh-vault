const heroMotion = document.querySelector("[data-hero-motion]");

if (heroMotion) {
	const toggle = heroMotion.querySelector("[data-hero-toggle]");
	const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");

	function setMotion(mode) {
		if (mode === "still") delete heroMotion.dataset.motion;
		else heroMotion.dataset.motion = mode;
		toggle.setAttribute(
			"aria-label",
			mode === "running" ? "Pause hero animation" : "Play hero animation",
		);
	}

	toggle.hidden = false;
	setMotion(reducedMotion.matches ? "still" : "running");
	toggle.addEventListener("click", () => {
		setMotion(heroMotion.dataset.motion === "running" ? "paused" : "running");
	});
	reducedMotion.addEventListener("change", (event) => {
		setMotion(event.matches ? "still" : "running");
	});
}
