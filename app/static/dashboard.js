function updateNavigation() {
    const section = location.hash || "#overview";
    for (const link of document.querySelectorAll(".sidebar nav a")) {
        const selected = link.hash === section;
        link.classList.toggle("active", selected);
        if (selected) {
            link.setAttribute("aria-current", "location");
        } else {
            link.removeAttribute("aria-current");
        }
    }
}

function initializeDashboard() {
    updateNavigation();
    document.querySelector("[data-reopen]")?.showModal();

    const toast = document.querySelector("[data-toast]");
    if (toast) {
        toast.addEventListener("animationend", () => toast.remove(), { once: true });
        const url = new URL(window.location.href);
        url.searchParams.delete("saved");
        history.replaceState(history.state, "", url);
    }

    const dark = document.documentElement.dataset.theme === "dark";
    document.querySelector("[data-theme-toggle]")?.setAttribute("aria-pressed", String(dark));
}

function toggleTheme(button) {
    const themeRoot = document.documentElement;
    const theme = themeRoot.dataset.theme === "dark" ? "light" : "dark";
    themeRoot.dataset.theme = theme;
    button.setAttribute("aria-pressed", String(theme === "dark"));
    try {
        localStorage.setItem("expim-theme", theme);
    } catch {
        // Переключение работает и без сохранения выбора.
    }
}

document.addEventListener("click", (event) => {
    const button = event.target.closest("button");
    if (button?.hasAttribute("data-open")) {
        document.getElementById(button.dataset.open)?.showModal();
    }
    if (button?.hasAttribute("data-close")) {
        button.closest("dialog")?.close();
    }
    if (button?.hasAttribute("data-theme-toggle")) {
        toggleTheme(button);
    }
});

window.addEventListener("hashchange", updateNavigation);
document.addEventListener("expim:dashboard-rendered", initializeDashboard);
initializeDashboard();
