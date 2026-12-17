for (const button of document.querySelectorAll("[data-open]")) {
    button.addEventListener("click", () => document.getElementById(button.dataset.open).showModal());
}

for (const button of document.querySelectorAll("[data-close]")) {
    button.addEventListener("click", () => button.closest("dialog").close());
}

const pendingForm = document.querySelector("[data-reopen]");
if (pendingForm) {
    pendingForm.showModal();
}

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

window.addEventListener("hashchange", updateNavigation);
updateNavigation();

const toast = document.querySelector("[data-toast]");
if (toast) {
    toast.addEventListener("animationend", () => toast.remove(), { once: true });
    const url = new URL(window.location.href);
    url.searchParams.delete("saved");
    history.replaceState(history.state, "", url);
}

const themeToggle = document.querySelector("[data-theme-toggle]");
const themeRoot = document.documentElement;
themeToggle.setAttribute("aria-pressed", String(themeRoot.dataset.theme === "dark"));
themeToggle.addEventListener("click", () => {
    const theme = themeRoot.dataset.theme === "dark" ? "light" : "dark";
    themeRoot.dataset.theme = theme;
    themeToggle.setAttribute("aria-pressed", String(theme === "dark"));
    try {
        localStorage.setItem("expim-theme", theme);
    } catch {
        // Переключение работает и без сохранения выбора.
    }
});
