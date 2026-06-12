function initHeroSlider() {
    const slider = document.getElementById("heroSlider");
    const dotsWrap = document.getElementById("heroDots");
    if (!slider || !dotsWrap) {
        return;
    }

    let images = [];
    try {
        images = JSON.parse(slider.dataset.images || "[]");
    } catch (_e) {
        images = [];
    }
    if (!images.length) {
        return;
    }

    let activeIndex = 0;
    images.forEach((_, index) => {
        const dot = document.createElement("button");
        dot.type = "button";
        dot.className = "hero-dot";
        if (index === 0) dot.classList.add("active");
        dot.addEventListener("click", () => {
            activeIndex = index;
            render();
        });
        dotsWrap.appendChild(dot);
    });

    function render() {
        slider.style.backgroundImage = `url('${images[activeIndex]}')`;
        const dots = dotsWrap.querySelectorAll(".hero-dot");
        dots.forEach((dot, i) => {
            dot.classList.toggle("active", i === activeIndex);
        });
    }

    render();
    setInterval(() => {
        activeIndex = (activeIndex + 1) % images.length;
        render();
    }, 5000);
}

function initDashboardCharts() {
    if (typeof Chart === "undefined" || !window.rsChartData) {
        return;
    }
    const data = window.rsChartData;

    const bookingCtx = document.getElementById("bookingStatusChart");
    if (bookingCtx) {
        new Chart(bookingCtx, {
            type: "doughnut",
            data: {
                labels: ["Pending", "Approved", "Rejected"],
                datasets: [
                    {
                        data: data.booking_status,
                        backgroundColor: ["#f7c873", "#43aa8b", "#e76f51"],
                    },
                ],
            },
            options: {
                plugins: { legend: { position: "bottom" } },
            },
        });
    }

    const foodCtx = document.getElementById("foodStatusChart");
    if (foodCtx) {
        new Chart(foodCtx, {
            type: "pie",
            data: {
                labels: ["Pending", "Approved", "Rejected"],
                datasets: [
                    {
                        data: data.food_status,
                        backgroundColor: ["#7aa2f7", "#4caf50", "#ef5350"],
                    },
                ],
            },
            options: {
                plugins: { legend: { position: "bottom" } },
            },
        });
    }

    const revenueCtx = document.getElementById("revenueChart");
    if (revenueCtx) {
        new Chart(revenueCtx, {
            type: "bar",
            data: {
                labels: data.revenue_labels,
                datasets: [
                    {
                        label: "INR",
                        data: data.revenue_values,
                        backgroundColor: "#1e4f8d",
                        borderRadius: 6,
                    },
                ],
            },
            options: {
                scales: {
                    y: { beginAtZero: true },
                },
                plugins: { legend: { display: false } },
            },
        });
    }
}

document.addEventListener("DOMContentLoaded", function () {
    initHeroSlider();
    initDashboardCharts();
});
