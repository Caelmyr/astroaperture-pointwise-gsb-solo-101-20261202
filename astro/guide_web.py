"""HTTP endpoints for the narrow-strip guiding desk."""

from io import BytesIO

from flask import Blueprint, jsonify, render_template, request, send_file

from image_lab.validation import Invalid, object_value

from . import raster
from .guide_store import GuideStore
from .guiding import sample_workcard


def create_guide_app(root):
    store = GuideStore(root)
    blueprint = Blueprint('guiding', __name__, url_prefix='/astro/guide')

    @blueprint.get('/')
    def desk():
        return render_template('guide.html')

    @blueprint.get('/sample')
    def sample():
        return jsonify(sample_workcard())

    @blueprint.get('/cards')
    def cards():
        return jsonify(store.list_cards())

    @blueprint.post('/cards')
    def create_card():
        payload = object_value(request.get_json(silent=True), '导星工卡')
        return jsonify(store.create_card(payload)), 201

    @blueprint.get('/cards/<key>')
    def open_card(key):
        return jsonify(store.open_card(key))

    @blueprint.get('/cards/<key>/old.png')
    def old_preview(key):
        field = store.old_raster(key)
        args = request.args
        data = raster.preview(field, args.get('black'), args.get('white'),
                              flag=args.get('saturated') == '1')
        return send_file(BytesIO(data), mimetype='image/png', max_age=0)

    @blueprint.get('/cards/<key>/old-source.png')
    def old_source(key):
        return send_file(store.directory(key) / 'old_source.png', mimetype='image/png',
                         as_attachment=True, download_name=f'guiding-old-{key[:8]}.png')

    @blueprint.post('/cards/<key>/sheet')
    def sign_sheet(key):
        body = object_value(request.get_json(silent=True), '拍摄单')
        return jsonify(store.sign_sheet(key, body.get('start'))), 201

    @blueprint.post('/cards/<key>/returns')
    def upload_return(key):
        file = request.files.get('image')
        if file is None or not file.filename:
            raise Invalid('请选择回片原片（线性 16 位灰度 PNG 或 TIFF）。')
        field = raster.decode(file.stream.read(raster.MAX_UPLOAD + 1))
        raw_cover = request.form.get('covered')
        if not raw_cover:
            raise Invalid('请填写回片实际覆盖的原站号。')
        try:
            covered = [int(item) for item in raw_cover.replace(',', ' ').split()]
        except ValueError as error:
            raise Invalid('覆盖站号必须是空格或逗号分隔的整数。') from error
        record, entry = store.add_return(key, field, covered, file.filename)
        return jsonify({'card': record, 'return': entry}), 201

    @blueprint.get('/cards/<key>/returns/<return_id>.png')
    def return_preview(key, return_id):
        field = store.return_raster(key, return_id)
        args = request.args
        data = raster.preview(field, args.get('black'), args.get('white'),
                              flag=args.get('saturated') == '1')
        return send_file(BytesIO(data), mimetype='image/png', max_age=0)

    return blueprint
