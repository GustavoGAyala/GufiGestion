(() => {
    const normalize = (value) => {
        const text = value.toLocaleLowerCase();
        return text.normalize
            ? text.normalize("NFD").replace(/[\u0300-\u036f]/g, "")
            : text;
    };

    document.querySelectorAll("[data-table-search]").forEach((input) => {
        const table = document.getElementById(input.dataset.tableSearch);
        const body = table && table.tBodies[0];
        if (!body) return;

        const rows = Array.from(body.rows).filter(
            (row) => !row.hasAttribute("data-empty-state")
        );
        const noResults = document.createElement("tr");
        noResults.dataset.noResults = "true";
        const message = document.createElement("td");
        message.colSpan = table.tHead
            ? table.tHead.rows[0].cells.length
            : 1;
        message.textContent = "No se encontraron coincidencias.";
        noResults.appendChild(message);
        noResults.hidden = true;
        body.appendChild(noResults);

        const filterRows = () => {
            const query = normalize(input.value.trim());
            let visibleRows = 0;
            rows.forEach((row) => {
                const visible = normalize(row.textContent).includes(query);
                row.hidden = !visible;
                if (visible) visibleRows += 1;
            });
            noResults.hidden = !query || visibleRows > 0 || rows.length === 0;
        };

        input.addEventListener("input", filterRows);
        filterRows();
    });
})();
