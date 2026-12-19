(function () {
    function initialize() {
        if (window.gufiDashboardResize) {
            window.removeEventListener("resize", window.gufiDashboardResize);
            window.gufiDashboardResize = null;
        }
        const dataElement = document.getElementById("dashboard-cashier-data");
        const summaryElement = document.getElementById("dashboard-summary-data");
        const canvas = document.getElementById("dashboard-chart");
        if (!dataElement || !summaryElement || !canvas) return;

        const cashiers = JSON.parse(dataElement.textContent || "[]");
        const summary = JSON.parse(summaryElement.textContent || "null") || {};
        const cashierSelect = document.getElementById("dashboard-cashier");
        const metricSelect = document.getElementById("dashboard-metric");
        const cards = Array.from(document.querySelectorAll("[data-panel-metric]"));
        const rows = Array.from(document.querySelectorAll("[data-cashier-row]"));
        const visibleInputs = Array.from(
            document.querySelectorAll("[data-dashboard-card]")
        );
        const metricLabels = {
            ventas: "Ventas",
            cantidad_ventas: "Operaciones",
            unidades: "Unidades",
            diferencia_abs: "Diferencia absoluta",
            diferencia_neta: "Diferencia neta",
        };

        function formatValue(metric, value) {
            if (
                metric === "ventas" ||
                metric === "diferencia_abs" ||
                metric === "diferencia_neta"
            ) {
                return new Intl.NumberFormat("es-AR", {
                    style: "currency",
                    currency: "ARS",
                    maximumFractionDigits: 0,
                }).format(value || 0);
            }
            return new Intl.NumberFormat("es-AR").format(value || 0);
        }

        function formatChartValue(metric, value) {
            const formatted = new Intl.NumberFormat("es-AR", {
                notation: "compact",
                maximumFractionDigits: 1,
            }).format(value);
            return metric === "ventas" ||
                metric === "diferencia_abs" ||
                metric === "diferencia_neta"
                ? "$" + formatted
                : formatted;
        }

        function selectedCashiers() {
            if (!cashierSelect || cashierSelect.value === "all") return cashiers;
            const selected = cashiers[Number(cashierSelect.value)];
            return selected ? [selected] : cashiers;
        }

        function renderChart() {
            const width = canvas.clientWidth;
            const height = canvas.clientHeight;
            if (!width || !height) return;

            const ratio = window.devicePixelRatio || 1;
            canvas.width = width * ratio;
            canvas.height = height * ratio;
            const context = canvas.getContext("2d");
            context.scale(ratio, ratio);

            const metric = metricSelect ? metricSelect.value : "ventas";
            const values = selectedCashiers()
                .map(function (cashier) {
                    return {
                        label: cashier.nombre,
                        value: Number(cashier[metric]) || 0,
                    };
                })
                .sort(function (left, right) {
                    return right.value - left.value;
                })
                .slice(0, 10);
            const padding = { top: 16, right: 12, bottom: 40, left: 18 };
            const chartWidth = Math.max(width - padding.left - padding.right, 1);
            const chartHeight = Math.max(height - padding.top - padding.bottom, 1);
            const max = Math.max(
                ...values.map(function (item) { return item.value; }),
                1
            );
            const primary = getComputedStyle(document.documentElement)
                .getPropertyValue("--app-primary").trim() || "#1e3a8a";
            const textColor = document.documentElement.dataset.theme === "dark"
                ? "#b0bdcf"
                : "#64748b";

            context.clearRect(0, 0, width, height);
            context.font = "12px system-ui, sans-serif";
            context.textAlign = "center";
            context.textBaseline = "top";
            const slotWidth = chartWidth / Math.max(values.length, 1);
            values.forEach(function (item, index) {
                const barWidth = Math.min(slotWidth * .56, 76);
                const barHeight = chartHeight * item.value / max;
                const x = padding.left + slotWidth * index + (slotWidth - barWidth) / 2;
                const y = padding.top + chartHeight - barHeight;
                context.fillStyle = primary;
                context.globalAlpha = .82;
                context.fillRect(x, y, barWidth, Math.max(barHeight, 2));
                context.globalAlpha = 1;
                context.fillStyle = textColor;

                const label = item.label.length > 15
                    ? item.label.slice(0, 13) + "…"
                    : item.label;
                context.fillText(label, x + barWidth / 2, height - padding.bottom + 9);
                context.textBaseline = "bottom";
                context.fillText(
                    formatChartValue(metric, item.value),
                    x + barWidth / 2,
                    y - 5
                );
                context.textBaseline = "top";
            });
            canvas.setAttribute("aria-label", metricLabels[metric] + " por cajero");
        }

        function renderSelection() {
            const selected = cashierSelect && cashierSelect.value !== "all"
                ? cashiers[Number(cashierSelect.value)]
                : null;
            rows.forEach(function (row) {
                row.hidden = Boolean(
                    selected && row.dataset.cashierRow !== cashierSelect.value
                );
            });
            cards.forEach(function (card) {
                const metric = card.dataset.panelMetric;
                if (metric === "cajeros") {
                    card.textContent = selected ? "1" : formatValue(metric, summary.cajeros);
                } else {
                    const value = selected ? selected[metric] : summary[metric];
                    card.textContent = formatValue(metric, value);
                }
            });
            renderChart();
        }

        function updateVisibleCards() {
            const storageKey = "gufi-dashboard-visible-stats";
            visibleInputs.forEach(function (input) {
                const metric = input.dataset.dashboardCard;
                document.querySelectorAll(
                    '.dashboard-card [data-panel-metric="' + metric + '"]'
                ).forEach(function (value) {
                    value.closest(".dashboard-card").hidden = !input.checked;
                });
            });
            try {
                localStorage.setItem(
                    storageKey,
                    JSON.stringify(visibleInputs.filter(function (input) {
                        return input.checked;
                    }).map(function (input) {
                        return input.dataset.dashboardCard;
                    }))
                );
            } catch (error) {
                console.warn("No se pudo guardar la configuración de estadísticas.", error);
            }
        }

        try {
            const saved = JSON.parse(
                localStorage.getItem("gufi-dashboard-visible-stats") || "null"
            );
            if (Array.isArray(saved)) {
                visibleInputs.forEach(function (input) {
                    input.checked = saved.includes(input.dataset.dashboardCard);
                });
            }
        } catch (error) {
            console.warn("No se pudo leer la configuración de estadísticas.", error);
        }

        if (cashierSelect) cashierSelect.addEventListener("change", renderSelection);
        if (metricSelect) metricSelect.addEventListener("change", renderChart);
        visibleInputs.forEach(function (input) {
            input.addEventListener("change", updateVisibleCards);
        });
        updateVisibleCards();
        renderSelection();

        window.gufiDashboardResize = renderChart;
        window.addEventListener("resize", renderChart);
    }

    document.addEventListener("gufi:content-loaded", initialize);
    initialize();
})();
