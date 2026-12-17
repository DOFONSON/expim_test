const status = document.getElementById("demo-status");
const files = [
    "app/__init__.py",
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

async function openDemo() {
    const pyodide = await loadPyodide();
    const resources = Promise.all(files.map(async (path) => {
        const response = await fetch(new URL("../" + path, import.meta.url));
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
    const html = await withDatabase(async () => {
        await syncDatabase(pyodide, true);
        demo.initialize();
        await syncDatabase(pyodide, false);
        return demo.render(location.pathname, location.search.slice(1));
    });
    const page = new DOMParser().parseFromString(html, "text/html");
    document.title = page.title;
    document.body.replaceChildren(...page.body.childNodes);

    for (const form of document.querySelectorAll("form[data-operation]")) {
        form.addEventListener("submit", async (event) => {
            event.preventDefault();
            const button = form.querySelector('button[type="submit"]');
            button.disabled = true;
            try {
                const redirectsTo = await withDatabase(async () => {
                    await syncDatabase(pyodide, true);
                    const formData = new URLSearchParams(new FormData(form));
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
                if (redirectsTo) {
                    location.assign(redirectsTo);
                }
            } catch (error) {
                console.error(error);
                showFormError(form, "Не удалось сохранить данные в браузере.");
            } finally {
                button.disabled = false;
            }
        });
    }
    await import("../app/static/dashboard.js");
    document.getElementById(location.hash.slice(1))?.scrollIntoView();
}

openDemo().catch((error) => {
    console.error(error);
    if (status.isConnected) {
        status.textContent = "Не удалось загрузить прототип. Обновите страницу или воспользуйтесь инструкцией локального запуска.";
    }
});
