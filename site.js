const mobileMenu = document.querySelector("[data-mobile-menu]");

if (mobileMenu) {
  const menuToggle = mobileMenu.querySelector("summary");

  mobileMenu.addEventListener("keydown", (event) => {
    if (event.key === "Escape" && mobileMenu.open) {
      event.preventDefault();
      mobileMenu.open = false;
      menuToggle.focus();
    }
  });

  mobileMenu.addEventListener("click", (event) => {
    const link = event.target.closest("a");
    if (!link || !link.hash) return;

    if (link.pathname === window.location.pathname) {
      document.getElementById(link.hash.slice(1))?.focus({ preventScroll: true });
    }
    mobileMenu.open = false;
  });

  document.addEventListener("click", (event) => {
    if (mobileMenu.open && !mobileMenu.contains(event.target)) mobileMenu.open = false;
  });

  window.matchMedia("(min-width: 761px)").addEventListener("change", (event) => {
    if (event.matches) mobileMenu.open = false;
  });
}

function revealVerification() {
  if (window.location.hash === "#verify-download") {
    const details = document.getElementById("verify-download");
    if (details) details.open = true;
  }
}

window.addEventListener("hashchange", revealVerification);
revealVerification();
