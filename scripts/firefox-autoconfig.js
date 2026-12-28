// HeapOS Firefox: the bookmarks bar is hidden while there is nothing to put on it and appears once something is
// saved (or arrives from a Firefox account). The first line of this file must stay a comment: Firefox skips it.
(() => {
  const VISIBILITY = "browser.toolbars.bookmarks.visibility";
  const HAD = "heap.bookmarks.had";       // what was there last time, so a choice made by hand is left alone
  const CLEANED = "heap.bookmarks.cleaned";
  const STOCK = /^https:\/\/(support\.mozilla\.org\/(products\/firefox|kb\/customize-firefox)|www\.mozilla\.org\/(contribute|about)\/)/;

  const start = async () => {
    const { PlacesUtils } = ChromeUtils.importESModule("resource://gre/modules/PlacesUtils.sys.mjs");
    const marks = PlacesUtils.bookmarks;

    const children = async guid => (await PlacesUtils.promiseBookmarksTree(guid))?.children || [];

    // a profile made before this: Mozilla's own bookmarks go, once; nobody else's are touched
    const clean = async () => {
      if (Services.prefs.getBoolPref(CLEANED, false)) return;
      for (const guid of [marks.toolbarGuid, marks.menuGuid]) {
        for (const item of await children(guid)) {
          const inside = item.children || [];
          if (item.uri && STOCK.test(item.uri)) await marks.remove(item.guid);
          else if (item.title === "Mozilla Firefox" && inside.length && inside.every(c => STOCK.test(c.uri || "")))
            await marks.remove(item.guid);
        }
      }
      Services.prefs.setBoolPref(CLEANED, true);
    };

    const update = async () => {
      const has = (await children(marks.toolbarGuid)).length + (await children(marks.unfiledGuid)).length > 0;
      if (Services.prefs.prefHasUserValue(HAD) && Services.prefs.getBoolPref(HAD) === has) return;
      Services.prefs.setStringPref(VISIBILITY, has ? "always" : "never");
      Services.prefs.setBoolPref(HAD, has);
      for (const win of Services.wm.getEnumerator("navigator:browser"))  // the windows already open, too
        win.setToolbarVisibility?.(win.document.getElementById("PersonalToolbar"), has ? "always" : "never", false);
    };

    await clean();
    await update();
    PlacesUtils.observers.addListener(["bookmark-added", "bookmark-removed", "bookmark-moved"],
      () => { update().catch(Cu.reportError); });
  };

  const ready = {
    observe() {
      Services.obs.removeObserver(ready, "browser-delayed-startup-finished");
      start().catch(Cu.reportError);
    },
  };
  Services.obs.addObserver(ready, "browser-delayed-startup-finished");
})();
