const skills = {
  matching: {
    title: "Power matching",
    dates: "December 2022 – October 2025",
    note: "Senior power matching engineer for almost three years. The work was technical and had to be exact.",
  },
  management: {
    title: "Project management",
    dates: "November 2025 – present",
    note: "Project manager. The plan has to hold up where the work is actually happening.",
  },
  delivery: {
    title: "Construction delivery",
    dates: "November 2025 – present",
    note: "Responsible for the build of a luxury house.",
  },
};

const buttons = document.querySelectorAll(".switcher button");
const title = document.querySelector("#skill-title");
const dates = document.querySelector("#skill-dates");
const note = document.querySelector("#skill-note");

function show(key) {
  const skill = skills[key];
  title.textContent = skill.title;
  dates.textContent = skill.dates;
  note.textContent = skill.note;
  buttons.forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.skill === key));
  });
}

buttons.forEach((button) => {
  button.addEventListener("click", () => show(button.dataset.skill));
});

show("matching");
