// Everything of the open project that a tool could change, as text (ASCII only, ES3): SBKomaDigest().
// ae_koma_check.jsx and gui_koma_real_ae_check.py compare it before and after SyncBridge has read the project.
SBKomaDigest = (function () {
    function keysOf(prop) {
        var text = [prop.matchName, prop.selected], k;
        try { text.push(prop.expression); } catch (e1) {}
        for (k = 1; k <= prop.numKeys; k++) {
            text.push(prop.keyTime(k) + '=' + prop.keyValue(k) + ',' + prop.keyInInterpolationType(k) + ',' +
                      prop.keyOutInterpolationType(k) + ',' + prop.keySelected(k));
        }
        if (prop.numKeys === 0) { try { text.push(String(prop.value)); } catch (e2) {} }
        return text.join(' ');
    }

    return function () {
        var text = [], i, j, k, item, layer, group, prop;
        for (i = 1; i <= app.project.numItems; i++) {
            item = app.project.item(i);
            text.push(item.id + ' ' + item.name + ' ' + item.comment + ' ' + item.label + ' ' + item.selected);
            if (!(item instanceof CompItem)) { continue; }
            text.push([item.width, item.height, item.duration, item.frameRate, item.time, item.workAreaStart,
                       item.workAreaDuration, item.numLayers, item.displayStartTime].join(' '));
            for (j = 1; j <= item.numLayers; j++) {
                layer = item.layer(j);
                text.push([layer.id, layer.name, layer.index, layer.enabled, layer.selected, layer.startTime, layer.inPoint,
                           layer.outPoint, layer.stretch, layer.timeRemapEnabled, layer.locked, layer.comment].join(' '));
                group = layer.property('ADBE Transform Group');
                for (k = 1; k <= group.numProperties; k++) { text.push(keysOf(group.property(k))); }
                prop = layer.property('ADBE Time Remapping');
                if (prop) { text.push(keysOf(prop)); }
            }
        }
        return text.join('\n');
    };
}());
