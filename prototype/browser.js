const status = document.getElementById("demo-status");
const assetVersion = new URL(import.meta.url).search;
const files = [
    "app/store.py",
    "app/web.py",
    "app/table_views.py",
    "app/schema.sql",
    "app/report.sql",
    "app/templates/dashboard.html",
    "prototype/browser.py",
];

try {
    if (localStorage.getItem("expim-theme") === "dark") {
        document.documentElement.dataset.theme = "dark";
    }
} catch {
    // Настройка темы может быть недоступна в приватном режиме.
}

function syncDatabase(pyodide, load) {
    return new Promise((resolve, reject) => {
        pyodide.FS.syncfs(load, (error) => error ? reject(error) : resolve());
    });
}

function withDatabase(work) {
    return navigator.locks ? navigator.locks.request("expim-demo-database", work) : work();
}

function showFormError(form, message) {
    let notice = form.querySelector(".notice.error");
    if (!notice) {
        notice = document.createElement("p");
        notice.className = "notice error";
        notice.setAttribute("role", "alert");
        form.prepend(notice);
    }
    notice.textContent = message;
}

function showNavigationError(error) {
    console.error(error);
    const main = document.querySelector("main");
    if (main) {
        showFormError(main, "Не удалось обновить отчёт. Попробуйте ещё раз.");
    }
}

async function saveOperation(pyodide, demo, form, formData) {
    return withDatabase(async () => {
        await syncDatabase(pyodide, true);
        const result = demo.submit(location.pathname, location.search.slice(1), form.dataset.operation, formData.toString());
        try {
            const [kind, value] = result.toJs();
            if (kind === "error") {
                showFormError(form, value);
                return null;
            }
            await syncDatabase(pyodide, false);
            return value;
        } finally {
            result.destroy();
        }
    });
}

async function openDemo() {
    const pyodide = await loadPyodide();
    const resources = Promise.all(files.map(async (path) => {
        const url = new URL("../" + path, import.meta.url);
        url.search = assetVersion;
        const response = await fetch(url);
        if (!response.ok) {
            throw new Error("Не удалось загрузить " + path);
        }
        return [path, new Uint8Array(await response.arrayBuffer())];
    }));
    const [, content] = await Promise.all([pyodide.loadPackage(["sqlite3", "jinja2"]), resources]);
    for (const [path, bytes] of content) {
        const destination = pyodide.FS.cwd() + "/" + path;
        pyodide.FS.mkdirTree(destination.slice(0, destination.lastIndexOf("/")));
        pyodide.FS.writeFile(destination, bytes);
    }
    pyodide.FS.mkdir("/expim-demo");
    pyodide.FS.mount(pyodide.FS.filesystems.IDBFS, {}, "/expim-demo");
    const demo = pyodide.pyimport("prototype.browser");
    await withDatabase(async () => {
        await syncDatabase(pyodide, true);
        demo.initialize();
        await syncDatabase(pyodide, false);
    });

    let renderedQuery;
    function render(url, push = false) {
        const html = demo.render(url.pathname, url.search.slice(1));
        const page = new DOMParser().parseFromString(html, "text/html");
        const scroll = [window.scrollX, window.scrollY];
        const lists = new Map(Array.from(document.querySelectorAll(".table-scroll, .sale-list"),
            (list) => [list.closest("section").id, [list.scrollLeft, list.scrollTop]]));
        const active = document.activeElement;
        const activeSection = active?.closest("section[id]")?.id;
        const sortLabel = active?.matches(".sort-link") ? active.dataset.sortColumn : null;
        const searchField = active?.matches('input[type="search"]') ? active.name : null;
        if (push && url.href !== location.href) {
            history.pushState(null, "", url);
        }
        document.title = page.title;
        document.body.replaceChildren(...page.body.childNodes);
        for (const list of document.querySelectorAll(".table-scroll, .sale-list")) {
            const section = list.closest("section").id;
            const position = lists.get(section);
            if (position) {
                list.scrollLeft = position[0];
                if ("#" + section !== url.hash) {
                    list.scrollTop = position[1];
                }
            }
        }
        window.scrollTo(...scroll);
        if (activeSection && sortLabel) {
            document.getElementById(activeSection)?.querySelector(
                '.sort-link[data-sort-column="' + CSS.escape(sortLabel) + '"]'
            )?.focus({ preventScroll: true });
        }
        if (searchField) {
            document.querySelector('input[name="' + CSS.escape(searchField) + '"]')?.focus({ preventScroll: true });
        }
        document.dispatchEvent(new Event("expim:dashboard-rendered"));
        renderedQuery = location.search;
    }

    document.addEventListener("submit", async (event) => {
        const form = event.target;
        if (!form.matches(".table-search, .period-filter, form[data-operation]")) {
            return;
        }
        event.preventDefault();
        const formData = new URLSearchParams(new FormData(form, event.submitter));
        if (!form.dataset.operation) {
            try {
                const url = new URL(form.action);
                url.search = formData.toString();
                render(url, true);
            } catch (error) {
                showNavigationError(error);
            }
            return;
        }

        const button = form.querySelector('button[type="submit"]');
        button.disabled = true;
        try {
            const redirect = await saveOperation(pyodide, demo, form, formData);
            if (redirect) {
                render(new URL(redirect, location.href), true);
            }
        } catch (error) {
            console.error(error);
            showFormError(form, "Не удалось обновить данные в браузере.");
        } finally {
            button.disabled = false;
        }
    });

    document.addEventListener("click", (event) => {
        const link = event.target.closest(".sort-link, .table-search a, .period-filter a");
        if (!link || event.defaultPrevented || event.button !== 0 ||
            event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) {
            return;
        }
        event.preventDefault();
        try {
            render(new URL(link.href), true);
        } catch (error) {
            showNavigationError(error);
        }
    });

    window.addEventListener("popstate", () => {
        if (location.search !== renderedQuery) {
            try {
                render(new URL(location.href));
            } catch (error) {
                showNavigationError(error);
            }
        }
    });

    render(new URL(location.href));
    await import("../app/static/dashboard.js" + assetVersion);
    renderedQuery = location.search;
    document.getElementById(location.hash.slice(1))?.scrollIntoView();
}

openDemo().catch((error) => {
    console.error(error);
    if (status.isConnected) {
        status.textContent = "Не удалось загрузить прототип. Обновите страницу или воспользуйтесь инструкцией локального запуска.";
    }
});
