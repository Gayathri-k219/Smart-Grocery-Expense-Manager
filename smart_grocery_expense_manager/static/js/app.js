document.addEventListener("DOMContentLoaded", () => {
  const search = document.getElementById("tableSearch");
  if (search) {
    search.addEventListener("input", () => {
      const term = search.value.toLowerCase();
      document.querySelectorAll("#expenseTable tbody tr").forEach(row => {
        row.style.display = row.innerText.toLowerCase().includes(term) ? "" : "none";
      });
    });
  }
});
