// A generic `data-confirm="..."` guard for <form> submissions, so pages
// never need an inline onsubmit="" handler — those count as inline
// script for Content-Security-Policy purposes (NFR-SEC-05), and this one
// small listener covers every current and future use of the pattern.
document.addEventListener("submit", (event) => {
  const message = event.target.getAttribute("data-confirm");
  if (message && !window.confirm(message)) {
    event.preventDefault();
  }
});
