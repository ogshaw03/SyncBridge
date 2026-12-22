// The characters' timing (D-57) measured in After Effects itself. ASCII only (ExtendScript, ES3).
//
//   py -3 tools/koma/ae_koma_check.py pictures <folder>     the numbered pictures, and the folder's name for this script
//   ae.ps1 -Run tools\koma\ae_koma_check.jsx                (skill ae-tool-verify) builds the comps, reads them with the
//                                                           panel's layerRemaps, renders every frame
//   py -3 tools/koma/ae_koma_check.py compare <folder>      the picture AE rendered against SyncBridge's number
//
// Works in an empty project or its own (comps VERIFY_KOMA_*), never in the user's.
(function () {
    var here = new File($.fileName).parent, repo = here.parent.parent;
    var where = new File(Folder.temp.fsName + '/syncbridge_koma_ae.txt'), out, results, NUMBERS = 48;
    var PREFIX = /^VERIFY_KOMA_/;

    where.encoding = 'UTF-8';
    where.open('r');
    out = where.read().replace(/^\s+|\s+$/g, '');
    where.close();
    $.evalFile(new File(repo.fsName + '/after_effects/jsx/syncbridge_cep_host.jsx'));
    $.evalFile(new File(here.fsName + '/ae_digest.jsx'));
    results = { ae: app.version, started: new Date().toString(), comps: [], notes: [] };

    function save(done) {
        var f = new File(out + '/ae_result.json');
        results.done = !!done;
        f.encoding = 'UTF-8';
        f.open('w');
        f.write(SBJSON.stringify(results));
        f.close();
    }

    function guard() {
        var p = app.project, i, item;
        if (p && p.numItems > 0) {
            for (i = 1; i <= p.numItems; i++) {
                item = p.item(i);
                if (item instanceof CompItem && !PREFIX.test(item.name)) { return false; }
            }
            if (p.file !== null && !/^VERIFY_KOMA/.test(decodeURI(p.file.name))) { return false; }
            p.close(CloseOptions.DO_NOT_SAVE_CHANGES);
        }
        return true;
    }

    function footage(name, fps) {
        var options = new ImportOptions(new File(out + '/pictures/' + name)), item;
        options.sequence = true;
        options.forceAlphabetical = false;
        item = app.project.importFile(options);
        item.mainSource.conformFrameRate = fps;
        return item;
    }

    function addComp(name, fps, frames, sizeOf) {
        return app.project.items.addComp('VERIFY_KOMA_' + name, sizeOf.width, sizeOf.height, 1, frames / fps, fps);
    }

    function remap(layer) {
        layer.timeRemapEnabled = true;
        return layer.property('ADBE Time Remapping');
    }

    function clearKeys(prop, keep) {
        while (prop.numKeys > keep) { prop.removeKey(prop.numKeys); }
    }

    // hold keys: the source picture for every comp frame, a key where it changes (offset: comp frames, for off-frame keys)
    function hold(layer, numbers, compFps, sourceFps, offset) {
        var prop = remap(layer), i, k, at;
        for (i = 0; i < numbers.length; i++) {
            if (i === 0 || numbers[i] !== numbers[i - 1]) {
                at = i === 0 ? 0 : (i + (offset || 0)) / compFps;
                prop.setValueAtTime(at, numbers[i] / sourceFps);
            }
        }
        for (k = prop.numKeys; k >= 1; k--) {
            if (Math.round(prop.keyTime(k) * compFps) >= numbers.length) { prop.removeKey(k); }
        }
        for (k = 1; k <= prop.numKeys; k++) {
            prop.setInterpolationTypeAtKey(k, KeyframeInterpolationType.HOLD, KeyframeInterpolationType.HOLD);
        }
        return prop;
    }

    // two linear keys from picture a to picture b over the comp's frames
    function ramp(layer, a, b, frames, compFps, sourceFps) {
        var prop = remap(layer), k;
        prop.setValueAtTime(0, a / sourceFps);
        prop.setValueAtTime((frames - 1) / compFps, b / sourceFps);
        for (k = prop.numKeys; k >= 1; k--) {
            if (k !== prop.nearestKeyIndex(0) && k !== prop.nearestKeyIndex((frames - 1) / compFps)) { prop.removeKey(k); }
        }
        return prop;
    }

    function pattern(cycle, count) {
        var list = [], i;
        for (i = 0; i < count; i++) {
            list.push(Math.min(Math.floor(i / cycle.length) * cycle.length + cycle[i % cycle.length], NUMBERS - 1));
        }
        return list;
    }

    function ask(query) {
        var t0 = new Date().getTime(), answer = SBJSON.parse(SBCep.layerRemaps(SBJSON.stringify(query)));
        answer.ms = new Date().getTime() - t0;
        return answer;
    }

    function linkOf(comp, layer, print) {
        return { comp_id: comp.id, comp: comp.name, layer_id: layer.id, layer: layer.name, print: print || null };
    }

    // saveFrameToPng only queues the picture: AE writes the files after the script has ended
    function render(comp, frames) {
        var folder = new Folder(out + '/rendered/' + comp.name), i;
        folder.create();
        for (i = 0; i < frames; i++) {
            comp.saveFrameToPng(i * comp.frameDuration, new File(folder.fsName + '/' + i + '.png'));
        }
    }

    function build(sequences) {
        var A = [0, 1, 1, 3, 3, 5], cases = [], c, l, inner, i, p;
        function add(name, compFps, source, frames, setup) {
            c = addComp(name, compFps, frames, source);
            l = c.layers.add(source);
            l.name = 'charaA_cel';
            setup(l, c);
            cases.push({ comp: c, layer: l, frames: frames });
        }
        add('hold24', 24, sequences.s24, 48, function (x) { hold(x, pattern(A, 48), 24, 24); });
        add('hold23976', 23.976, sequences.s23976, 48, function (x) { hold(x, pattern(A, 48), 23.976, 23.976); });
        add('hold2997', 29.97, sequences.s2997, 48, function (x) { hold(x, pattern(A, 48), 29.97, 29.97); });
        add('hold30', 30, sequences.s30, 48, function (x) { hold(x, pattern([0, 0, 0, 3, 3, 3, 6, 6], 48), 30, 30); });
        add('source24_in30', 30, sequences.s24, 48, function (x) { ramp(x, 0, 37, 48, 30, 24); });
        add('linear_half', 24, sequences.s24, 48, function (x) { ramp(x, 0, 23.5, 48, 24, 24); });
        add('linear_same', 24, sequences.s24, 48, function (x) { ramp(x, 0, 47, 48, 24, 24); });
        add('reverse', 24, sequences.s24, 48, function (x) { ramp(x, 47, 0, 48, 24, 24); });
        add('reverse23976', 23.976, sequences.s23976, 48, function (x) { ramp(x, 47, 0, 48, 23.976, 23.976); });
        add('ease', 24, sequences.s24, 48, function (x) {
            var prop = ramp(x, 0, 40, 48, 24, 24), ease = new KeyframeEase(0, 60), k;
            for (k = 1; k <= prop.numKeys; k++) { prop.setTemporalEaseAtKey(k, [ease], [ease]); }
        });
        add('expression', 24, sequences.s24, 48, function (x) { remap(x).expression = 'Math.floor(time*8+0.0001)/8'; });
        add('posterize', 24, sequences.s24, 48, function (x) { remap(x).expression = 'posterizeTime(8); value'; });
        add('moved_layer', 24, sequences.s24, 48, function (x) {
            hold(x, pattern(A, 48), 24, 24);
            x.startTime = -5 / 24;                          // the keys go with the layer
            x.outPoint = 2;
        });
        add('keys_between_frames', 24, sequences.s24, 48, function (x) { hold(x, pattern(A, 48), 24, 24, 0.4); });
        add('key_just_after', 24, sequences.s24, 48, function (x) { hold(x, pattern(A, 48), 24, 24, 0.0005); });
        add('number1001', 24, sequences.s1001, 48, function (x) { hold(x, pattern(A, 48), 24, 24); });
        add('conformed12', 24, sequences.s12, 48, function (x) { ramp(x, 0, 23.5, 48, 24, 12); });
        add('looped', 24, sequences.loop, 60, function (x) { ramp(x, 0, 59, 60, 24, 24); });
        inner = addComp('inner', 24, 48, sequences.s24);
        inner.layers.add(sequences.s24);
        add('precomp', 24, inner, 48, function (x) { hold(x, pattern(A, 48), 24, 24); });
        // the shot: three characters, a BG without a Time Remap
        c = addComp('shot', 24, 48, sequences.s24);
        c.layers.add(sequences.s24).name = 'BG';
        p = { charaC_cel: [0, 1, 2, 2, 2, 2], charaB_cel: [0, 0, 0, 3, 3, 3, 6, 6], charaA_cel: A };
        for (i in p) {
            if (p.hasOwnProperty(i)) {
                l = c.layers.add(sequences.s24);
                l.name = i;
                hold(l, pattern(p[i], 48), 24, 24);
            }
        }
        cases.shot = c;
        return cases;
    }

    function speed(source) {
        var comp = addComp('long', 24, 1440, source), i, k, layer, prop, times, values, links = [], first, again;
        for (i = 0; i < 6; i++) {
            layer = comp.layers.add(source);
            layer.name = 'long' + i;
            prop = remap(layer);
            times = [];
            values = [];
            for (k = 0; k < 480; k++) { times.push(k * 3 / 24); values.push((k % 48) / 24); }
            prop.setValuesAtTimes(times, values);
            for (k = 1; k <= prop.numKeys; k++) {
                prop.setInterpolationTypeAtKey(k, KeyframeInterpolationType.HOLD, KeyframeInterpolationType.HOLD);
            }
            links.push(linkOf(comp, layer));
        }
        first = ask({ list: true, layers: links });
        for (i = 0; i < links.length; i++) { links[i].print = first.remaps[i].print; }
        again = ask({ list: true, layers: links });
        results.speed = { layers: 6, frames: 1440, keys: 480, first_ms: first.ms, unchanged_ms: again.ms,
                          unchanged: again.remaps[0].unchanged === true && again.remaps[5].unchanged === true };
        comp.remove();
    }

    try {
        if (!guard()) { results.aborted = 'The open project is not a verification project.'; save(true); return; }
        app.newProject();                       // its settings stay: AE hands them on to the user's next project
        app.beginSuppressDialogs();
        var sequences = { s24: footage('charaA.0001.png', 24), s23976: footage('charaA.0001.png', 23.976),
                          s2997: footage('charaA.0001.png', 29.97), s30: footage('charaA.0001.png', 30),
                          s12: footage('charaA.0001.png', 12), loop: footage('charaA.0001.png', 24),
                          s1001: footage('charaN.1001.png', 24) }, cases, i, answer, before, after, shot, links, revision;
        sequences.loop.mainSource.loop = 2;
        cases = build(sequences);
        cases.shot.openInViewer();
        cases.shot.layer(2).selected = true;
        cases.shot.time = 7 / 24;

        before = SBKomaDigest();
        revision = app.project.revision;
        for (i = 0; i < cases.length; i++) {
            answer = ask({ layers: [linkOf(cases[i].comp, cases[i].layer)] });
            results.comps.push({ name: cases[i].comp.name, frames: cases[i].frames, remap: answer.remaps[0], ms: answer.ms });
        }
        shot = cases.shot;
        results.shot = ask({ list: true, prints: true, focus: true, layers: [] });
        links = [];
        for (i = 1; i <= shot.numLayers; i++) { links.push(linkOf(shot, shot.layer(i))); }
        links.push({ comp_id: shot.id, comp: shot.name, layer_id: 999999, layer: 'gone', print: null });
        links.push({ comp_id: 999999, comp: 'gone', layer_id: 1, layer: 'x', print: null });
        results.linked = ask({ layers: links });
        results.quiet = ask({ list: true, layers: [linkOf(shot, shot.layer(1), results.linked.remaps[0].print)] });
        after = SBKomaDigest();
        results.unchanged = { same: before === after, length: before.length, revision: [revision, app.project.revision],
                              active: app.project.activeItem ? app.project.activeItem.name : null };
        save(false);

        speed(sequences.s24);
        save(false);
        for (i = 0; i < cases.length; i++) { render(cases[i].comp, cases[i].frames); }
        app.project.save(new File(out + '/VERIFY_KOMA.aep'));
        app.endSuppressDialogs(false);
    } catch (e) {
        results.error = String(e) + ' line ' + e.line;
        try { app.endSuppressDialogs(false); } catch (e3) {}
    }
    save(true);
})();
