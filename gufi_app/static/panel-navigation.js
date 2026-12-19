(function () {
    const content = document.querySelector(".contenedor-principal .estadisticas");
    if (!content) return;
    const mobileMenuToggle = document.getElementById("mobile-menu-toggle");
    const panelSidebar = document.getElementById("panel-sidebar");
    const panelContainer = content.closest(".contenedor-principal");

    if (mobileMenuToggle && panelSidebar && panelContainer) {
        mobileMenuToggle.addEventListener("click", function () {
            const open = mobileMenuToggle.getAttribute("aria-expanded") !== "true";
            mobileMenuToggle.setAttribute("aria-expanded", String(open));
            mobileMenuToggle.textContent = open ? "Cerrar menú" : "Abrir menú";
            panelContainer.classList.toggle("mobile-menu-open", open);
        });
        panelSidebar.addEventListener("click", function (event) {
            if (!event.target.closest("a")) return;
            mobileMenuToggle.setAttribute("aria-expanded", "false");
            mobileMenuToggle.textContent = "Abrir menú";
            panelContainer.classList.remove("mobile-menu-open");
        });
    }

    function scopedStylesheet(cssText) {
        const probe = document.createElement("style");
        probe.textContent = cssText;
        document.head.appendChild(probe);
        const rules = probe.sheet ? Array.from(probe.sheet.cssRules) : [];
        probe.remove();

        function serialize(rule) {
            if (rule.type === CSSRule.STYLE_RULE) {
                const selectors = rule.selectorText.split(",").map(function (selector) {
                    selector = selector.trim();
                    if (selector === ".estadisticas" || selector.startsWith(".estadisticas ")) {
                        return selector;
                    }
                    const root = /^(html|body|:root)/.exec(selector);
                    if (
                        root &&
                        (!selector[root[0].length] ||
                            " .#[:>+~".includes(selector[root[0].length]))
                    ) {
                        return ".estadisticas" + selector.slice(root[0].length);
                    }
                    return ".estadisticas " + selector;
                });
                return selectors.join(", ") + "{" + rule.style.cssText + "}";
            }
            if (rule.type === CSSRule.MEDIA_RULE || rule.type === CSSRule.SUPPORTS_RULE) {
                return rule.cssText.slice(0, rule.cssText.indexOf("{") + 1) +
                    Array.from(rule.cssRules).map(serialize).join("") + "}";
            }
            return rule.cssText;
        }

        return rules.map(serialize).join("");
    }

    function addPageStyles(page) {
        document.querySelectorAll("[data-panel-page-style]").forEach(function (style) {
            style.remove();
        });
        page.querySelectorAll("style").forEach(function (pageStyle) {
            if (pageStyle.closest(".gufi-menu-fijo")) return;
            const style = document.createElement("style");
            style.dataset.panelPageStyle = "true";
            style.textContent = scopedStylesheet(pageStyle.textContent);
            document.head.appendChild(style);
        });
        page.querySelectorAll('link[rel="stylesheet"]').forEach(function (pageLink) {
            const url = new URL(pageLink.href, window.location.href);
            if (url.origin !== window.location.origin || url.pathname.endsWith("/app-theme.css")) {
                return;
            }
            const exists = Array.from(document.querySelectorAll('link[rel="stylesheet"]'))
                .some(function (link) { return link.href === url.href; });
            if (!exists) {
                const link = document.createElement("link");
                link.rel = "stylesheet";
                link.href = url.href;
                link.dataset.panelPageStyle = "true";
                document.head.appendChild(link);
            }
        });
    }

    function findPageContent(page) {
        const dashboard = page.querySelector(".contenedor-principal .estadisticas");
        if (dashboard) {
            const wrapper = document.createElement("div");
            wrapper.className = "dashboard-loaded-content";
            wrapper.appendChild(dashboard.cloneNode(true));
            ["dashboard-cashier-data", "dashboard-summary-data"].forEach(function (id) {
                const data = page.getElementById(id);
                if (data) wrapper.appendChild(data.cloneNode(true));
            });
            return wrapper;
        }
        const pageContent = page.querySelector("main") ||
            page.querySelector(".panel") ||
            page.querySelector(".contenedor") ||
            page.querySelector(".container");
        if (pageContent) return pageContent;

        const fallback = page.body.cloneNode(true);
        fallback.querySelectorAll(
            "header, .gufi-menu-fijo, script, style, link[rel='stylesheet']"
        ).forEach(function (element) {
            element.remove();
        });
        return fallback;
    }

    function runPageScripts(page) {
        page.querySelectorAll("script").forEach(function (original) {
            if (original.closest(".gufi-menu-fijo")) return;
            if (original.src) {
                const scriptUrl = new URL(original.src, window.location.href);
                if (
                    scriptUrl.origin !== window.location.origin ||
                    /\/(app-theme|panel-navigation|panel-dashboard)\.js$/.test(scriptUrl.pathname)
                ) return;
            } else if (!original.textContent.trim()) {
                return;
            }

            const script = document.createElement("script");
            Array.from(original.attributes).forEach(function (attribute) {
                script.setAttribute(attribute.name, attribute.value);
            });
            if (original.src) {
                script.onerror = function () {
                    showNavigationError(new Error("No se pudo cargar un recurso de esta página."));
                };
                script.src = original.src;
                document.body.appendChild(script);
            } else {
                script.textContent = original.textContent;
                content.appendChild(script);
            }
        });
    }

    function showNavigationError(error) {
        const message = document.createElement("p");
        message.className = "dashboard-navigation-error";
        message.setAttribute("role", "alert");
        message.textContent = "No se pudo cargar esta sección. " + error.message;
        content.prepend(message);
    }

    function viewFromHash() {
        const prefix = "#view=";
        if (!window.location.hash.startsWith(prefix)) return null;
        try {
            const url = new URL(
                decodeURIComponent(window.location.hash.slice(prefix.length)),
                window.location.origin
            );
            return url.origin === window.location.origin ? url : null;
        } catch (error) {
            console.warn("No se pudo restaurar la sección del panel.", error);
            return null;
        }
    }

    function shellUrlForView(url) {
        const shellUrl = new URL(window.location.href);
        shellUrl.hash = "view=" + encodeURIComponent(
            new URL(url, window.location.origin).pathname +
            new URL(url, window.location.origin).search
        );
        return shellUrl.href;
    }

    async function navigate(url, addHistory) {
        content.classList.add("dashboard-content-loading");
        try {
            const response = await fetch(url, {
                headers: { "X-Requested-With": "XMLHttpRequest" },
                credentials: "same-origin",
            });
            if (!response.ok) {
                throw new Error("El servidor respondió con " + response.status + ".");
            }
            if (new URL(response.url).pathname.endsWith("/login")) {
                window.location.assign(response.url);
                return;
            }

            const page = new DOMParser().parseFromString(await response.text(), "text/html");
            const pageContent = findPageContent(page);
            addPageStyles(page);
            content.replaceChildren(pageContent.cloneNode(true));
            document.title = page.title || document.title;
            if (addHistory) {
                window.history.pushState(
                    { panelUrl: response.url },
                    "",
                    shellUrlForView(response.url)
                );
            }
            runPageScripts(page);
            document.dispatchEvent(new CustomEvent("gufi:content-loaded"));
        } catch (error) {
            showNavigationError(error);
        } finally {
            content.classList.remove("dashboard-content-loading");
        }
    }

    document.addEventListener("click", function (event) {
        if (event.defaultPrevented || event.button !== 0 || event.metaKey ||
            event.ctrlKey || event.shiftKey || event.altKey) return;
        const link = event.target.closest("a[href]");
        if (!link || link.target || link.hasAttribute("download")) return;
        if (!link.closest(".menu-lateral, .estadisticas")) return;
        const url = new URL(link.href, window.location.href);
        if (url.origin !== window.location.origin ||
            /\/logout\/?$/.test(url.pathname) ||
            (url.pathname === window.location.pathname &&
                url.search === window.location.search &&
                !window.location.hash.startsWith("#view="))) {
            return;
        }
        event.preventDefault();
        navigate(url.href, true);
    });

    document.addEventListener("submit", function (event) {
        if (event.defaultPrevented) return;
        const form = event.target;
        if (!(form instanceof HTMLFormElement) || !content.contains(form) ||
            form.target || form.method.toLowerCase() === "dialog") return;
        const url = new URL(form.action || window.location.href, window.location.href);
        if (url.origin !== window.location.origin) return;

        event.preventDefault();
        const formData = event.submitter
            ? new FormData(form, event.submitter)
            : new FormData(form);
        const method = form.method.toUpperCase();
        if (method === "GET") {
            url.search = new URLSearchParams(formData).toString();
            navigate(url.href, true);
            return;
        }
        content.classList.add("dashboard-content-loading");
        fetch(url.href, {
            method: method,
            body: formData,
            credentials: "same-origin",
            headers: { "X-Requested-With": "XMLHttpRequest" },
        }).then(async function (response) {
            if (!response.ok) throw new Error("El servidor respondió con " + response.status + ".");
            if (new URL(response.url).pathname.endsWith("/login")) {
                window.location.assign(response.url);
                return null;
            }
            return { url: response.url, html: await response.text() };
        }).then(function (result) {
            if (!result) return;
            const page = new DOMParser().parseFromString(result.html, "text/html");
            const pageContent = findPageContent(page);
            addPageStyles(page);
            content.replaceChildren(pageContent.cloneNode(true));
            document.title = page.title || document.title;
            window.history.pushState(
                { panelUrl: result.url },
                "",
                shellUrlForView(result.url)
            );
            runPageScripts(page);
            document.dispatchEvent(new CustomEvent("gufi:content-loaded"));
        }).catch(showNavigationError).finally(function () {
            content.classList.remove("dashboard-content-loading");
        });
    });

    window.addEventListener("popstate", function (event) {
        const url = event.state && event.state.panelUrl
            ? event.state.panelUrl
            : viewFromHash() || "/panel";
        navigate(url, false);
    });

    const restoredView = viewFromHash();
    if (restoredView) navigate(restoredView.href, false);
})();
