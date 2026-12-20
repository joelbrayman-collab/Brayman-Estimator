/* Customer fields (27 Oct 2026): the province/state list follows the country; notes grow as you type. */
(function () {
  function wire(root) {
    var country = root.querySelector("[data-country-select]");
    var region = root.querySelector("[data-region-select]");
    if (country && region) {
      var sync = function () {
        var groups = region.querySelectorAll("optgroup");
        for (var i = 0; i < groups.length; i++) {
          var show = groups[i].getAttribute("data-country") === country.value;
          groups[i].hidden = !show;
          groups[i].disabled = !show;
        }
        var chosen = region.options[region.selectedIndex];
        if (chosen && chosen.parentNode.tagName === "OPTGROUP" && chosen.parentNode.disabled) region.value = "";
      };
      country.addEventListener("change", sync);
      sync();
    }
    var same = root.querySelectorAll("[data-same-as-project]");
    for (var m = 0; m < same.length; m++) {
      same[m].addEventListener("click", function (e) {
        var b = e.currentTarget, parts = ["street_address", "city", "postal_code"];
        for (var n = 0; n < parts.length; n++) {
          var input = root.querySelector('[data-address-part="' + parts[n] + '"]');
          if (input) input.value = b.getAttribute("data-" + parts[n]) || "";
        }
        var unit = root.querySelector('[data-address-part="unit"]');
        if (unit) unit.value = "";
        if (country && b.getAttribute("data-country")) {
          country.value = b.getAttribute("data-country");
          country.dispatchEvent(new Event("change"));
        }
        if (region) region.value = b.getAttribute("data-province_state") || region.value;
        var note = root.querySelector("[data-same-note]");
        if (note) note.textContent = "Filled in from " + b.getAttribute("data-project") + ". Check it, then press Save Client.";
      });
    }
    var notes = root.querySelectorAll("textarea[data-grow]");
    for (var j = 0; j < notes.length; j++) {
      var grow = function (el) { el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight + 2, 320) + "px"; };
      notes[j].addEventListener("input", function (e) { grow(e.target); });
    }
  }
  var all = document.querySelectorAll("[data-customer-fields]");
  for (var k = 0; k < all.length; k++) wire(all[k]);
})();
