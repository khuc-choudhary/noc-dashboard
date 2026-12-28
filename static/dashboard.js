// Refresh the live part of the page and the chart every 10 seconds.
const live = document.getElementById("live");
const pick = document.getElementById("pick");
let chart;

async function refreshLive() {
  // Don't replace the page while someone is using a control inside it.
  if (live.contains(document.activeElement)) return;
  const reply = await fetch("/live");
  if (reply.ok) live.innerHTML = await reply.text();
}

async function refreshChart() {
  if (!pick) return;
  const reply = await fetch("/api/response-times/" + pick.value);
  if (!reply.ok) return;
  const data = await reply.json();
  if (!chart) {
    Chart.defaults.font.family = getComputedStyle(document.body).fontFamily;
    Chart.defaults.color = "#5c5866";
    chart = new Chart(document.getElementById("chart"), {
      type: "line",
      data: { labels: [], datasets: [{ label: "ms", data: [], borderColor: "#5b2a86",
              borderWidth: 2, pointRadius: 2, pointBackgroundColor: "#5b2a86" }] },
      options: {
        animation: false, maintainAspectRatio: false,
        interaction: { mode: "index", intersect: false },
        plugins: { legend: { display: false } },
        scales: { x: { grid: { display: false }, ticks: { maxTicksLimit: 6, maxRotation: 0 } },
                  y: { beginAtZero: true, grid: { color: "#ebe8ef" }, border: { display: false } } },
      },
    });
  }
  chart.data.labels = data.labels;
  chart.data.datasets[0].data = data.values;
  chart.update();
}

function refresh() {
  // If the app was stopped, keep the last page and try again next time.
  refreshLive().catch(() => {});
  refreshChart().catch(() => {});
}

if (pick) pick.addEventListener("change", refreshChart);
refreshChart();
setInterval(refresh, 10000);
