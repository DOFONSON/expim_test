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
