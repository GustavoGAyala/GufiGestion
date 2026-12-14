(function () {
    const script = document.currentScript;
    const root = document.documentElement;
    const primaryColor = script.dataset.primaryColor || "#1e3a8a";
    const storageKey = script.dataset.themeKey || "gufi-theme-global";
    const stylesheet = document.createElement("link");
    stylesheet.rel = "stylesheet";
    stylesheet.href = new URL("app-theme.css", script.src).href;
    document.head.appendChild(stylesheet);
    root.style.setProperty("--app-primary", primaryColor);

    let theme = "light";
    try {
        theme = localStorage.getItem(storageKey) || theme;
    } catch (error) {
        console.warn("No se pudo leer la preferencia de tema.", error);
    }

    function applyTheme(value) {
        theme = value;
        root.dataset.theme = theme;
        const label = theme === "dark"
            ? "Cambiar a fondo claro"
            : "Cambiar a fondo oscuro";
        toggle.title = label;
        toggle.setAttribute("aria-label", label);
        toggle.setAttribute("aria-pressed", String(theme === "dark"));
        toggle.innerHTML = theme === "dark"
            ? '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"></circle><path d="M12 2v2m0 16v2M4.93 4.93l1.42 1.42m11.3 11.3 1.42 1.42M2 12h2m16 0h2M4.93 19.07l1.42-1.42m11.3-11.3 1.42-1.42"></path></svg>'
            : '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true"><path d="M20.5 15.5A8.5 8.5 0 0 1 8.5 3.5 8.5 8.5 0 1 0 20.5 15.5Z"></path></svg>';
        try {
            localStorage.setItem(storageKey, theme);
        } catch (error) {
            console.warn("No se pudo guardar la preferencia de tema.", error);
        }
    }

    const toggle = document.createElement("button");
    toggle.type = "button";
    toggle.className = "gufi-theme-toggle";
    toggle.addEventListener("click", function () {
        applyTheme(theme === "dark" ? "light" : "dark");
    });
    const sessionContainer = document.querySelector(".sesion");
    const logoutLink = sessionContainer && Array.from(
        sessionContainer.querySelectorAll("a")
    ).find(function (link) {
        return link.textContent.trim().toLowerCase().includes("cerrar sesión");
    });
    if (logoutLink) {
        toggle.classList.add("gufi-theme-toggle-in-session");
        logoutLink.insertAdjacentElement("afterend", toggle);
    } else if (sessionContainer) {
        toggle.classList.add("gufi-theme-toggle-in-session");
        sessionContainer.appendChild(toggle);
    } else {
        document.body.appendChild(toggle);
    }
    applyTheme(theme);

    document.addEventListener("input", function (event) {
        if (event.target.matches('input[name="color_primario"]')) {
            root.style.setProperty("--app-primary", event.target.value);
        }
    });
})();
