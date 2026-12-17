// After Effects: select ONE layer that already has the keying effect (e.g. CorridorKey) applied,
// then File > Scripts > Run Script File. It shows the effect's match name and its parameter names.
// Paste the match name into PixelVerse Studio: Hand-off > After Effects > keying effect match name.
// Not tested in After Effects (no copy available when written).
(function () {
  var comp = app.project.activeItem;
  if (!(comp instanceof CompItem) || comp.selectedLayers.length !== 1) { alert("Select exactly one layer in a composition."); return; }
  var fx = comp.selectedLayers[0].property("ADBE Effect Parade");
  var out = [];
  for (var i = 1; i <= fx.numProperties; i++) {
    var e = fx.property(i);
    out.push("Effect " + i + ": " + e.name + "\n  matchName: " + e.matchName);
    for (var j = 1; j <= e.numProperties; j++) out.push("    param " + j + ": " + e.property(j).name);
  }
  alert(out.length ? out.join("\n") : "No effects on this layer.");
})();
