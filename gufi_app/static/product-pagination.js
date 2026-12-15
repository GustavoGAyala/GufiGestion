(() => {
    const table = document.getElementById("tabla-productos");
    const search = document.getElementById("buscar-productos");
    const previous = document.getElementById("pagina-anterior");
    const next = document.getElementById("pagina-siguiente");
    const status = document.getElementById("estado-paginacion");
    const body = table && table.tBodies[0];
    if (!table || !search || !previous || !next || !status || !body) return;

    const pageSize = 10;
    const rows = Array.from(body.rows).filter(
        (row) => !row.hasAttribute("data-empty-state")
    );
    const emptyState = body.querySelector("[data-empty-state]");
    const noResults = document.createElement("tr");
    const message = document.createElement("td");
    message.colSpan = table.tHead.rows[0].cells.length;
    message.textContent = "No se encontraron coincidencias.";
    noResults.appendChild(message);
    noResults.hidden = true;
    body.appendChild(noResults);

    const normalize = (value) => {
        const text = value.toLocaleLowerCase();
        return text.normalize
            ? text.normalize("NFD").replace(/[\u0300-\u036f]/g, "")
            : text;
    };

    let currentPage = 0;
    function render() {
        const query = normalize(search.value.trim());
        const matchingRows = rows.filter((row) =>
            normalize(row.textContent).includes(query)
        );
        const pageCount = Math.max(1, Math.ceil(matchingRows.length / pageSize));
        currentPage = Math.min(currentPage, pageCount - 1);
        const visibleRows = new Set(
            matchingRows.slice(currentPage * pageSize, (currentPage + 1) * pageSize)
        );

        rows.forEach((row) => {
            row.hidden = !visibleRows.has(row);
        });
        if (emptyState) emptyState.hidden = rows.length > 0;
        noResults.hidden = rows.length === 0 || !query || matchingRows.length > 0;

        previous.disabled = currentPage === 0;
        next.disabled = currentPage >= pageCount - 1;
        status.textContent =
            `Página ${currentPage + 1} de ${pageCount} · ` +
            `${matchingRows.length} productos`;
    }

    search.addEventListener("input", () => {
        currentPage = 0;
        render();
    });
    previous.addEventListener("click", () => {
        if (currentPage > 0) {
            currentPage -= 1;
            render();
        }
    });
    next.addEventListener("click", () => {
        currentPage += 1;
        render();
    });
    render();
})();
