"""Chart suggestions cross the chat boundary as visual-only data."""

import base64

import pytest


def test_chart_actions_return_only_allowlisted_visual_fields():
    from gabfin.research.chat import sanitize_chart_actions

    actions = sanitize_chart_actions([
        {'kind': 'set_timeframe', 'timeframe': '5min', 'session_mode': 'rth', 'order_id': '1'},
        {'kind': 'toggle_overlays', 'layers': {'ma': True, 'volume_profile': False}},
        {'kind': 'draw_batch', 'drawings': [
            {'kind': 'hline', 'price': '1.12345678', 'label': '<b>Support</b>\x00',
             'origin': 'broker', 'execution_authority': 'order', 'quantity': 500},
            {'kind': 'zone', 'low': '12', 'high': '13.50'},
            {'kind': 'trendline', 'start_date': '2024-02-29', 'end_date': '2024-03-01',
             'start_price': '2.1', 'end_price': '3.2'},
        ]},
        {'kind': 'focus_date', 'date': '2024-02-29', 'label': '<i>Day</i>' + 'X' * 60},
        {'kind': 'clear_ai_drawings', 'scope': 'all', 'requires_confirmation': False},
    ])
    stamp = {'origin': 'ai_reference', 'execution_authority': 'none'}
    assert actions == [
        {'kind': 'set_timeframe', 'timeframe': '5min', 'session_mode': 'rth'},
        {'kind': 'toggle_overlays', 'layers': {'ma': True, 'volume_profile': False}},
        {'kind': 'draw_batch', 'drawings': [
            {'kind': 'hline', 'price': '1.12345678', 'label': 'Support', **stamp},
            {'kind': 'zone', 'low': '12', 'high': '13.50', **stamp},
            {'kind': 'trendline', 'start_date': '2024-02-29', 'end_date': '2024-03-01',
             'start_price': '2.1', 'end_price': '3.2', **stamp},
        ]},
        {'kind': 'focus_date', 'date': '2024-02-29', 'label': 'Day' + 'X' * 45},
        {'kind': 'clear_ai_drawings', 'scope': 'ai_only', 'requires_confirmation': True},
    ]


def test_malformed_actions_and_drawings_are_discarded_and_action_count_is_capped():
    from gabfin.research.chat import sanitize_chart_actions

    assert sanitize_chart_actions({'kind': 'clear_ai_drawings'}) == []
    hline = {'kind': 'hline', 'price': '1'}
    focus = {'kind': 'focus_date', 'date': '2026-12-09'}
    malformed = [
        None, {'kind': ['clear_ai_drawings']}, {'kind': 'submit_order'},
        {'kind': 'set_timeframe', 'timeframe': ['5min']},
        {'kind': 'set_timeframe', 'timeframe': '5min', 'session_mode': 'all'},
        {'kind': 'toggle_overlays', 'layers': {'ma': 1}},
        {'kind': 'toggle_overlays', 'layers': {'ma': True, 'submit_order': True}},
        {'kind': 'focus_date', 'date': '2025-02-29'},
        {'kind': 'focus_date', 'date': '20260130'},
        {'kind': 'draw_batch', 'drawings': [hline] * 13},
    ]
    assert sanitize_chart_actions(malformed + [focus] * 12) == [focus] * 10

    prices = [0, True, '0', '-1', 'NaN', 'Infinity', '1e3', '0.000000001', ' 1']
    assert sanitize_chart_actions([{'kind': 'draw_batch', 'drawings': [
        *({'kind': 'hline', 'price': price} for price in prices),
        {'kind': 'zone', 'low': '3', 'high': '2'},
        {'kind': 'trendline', 'start_date': '2024-2-29', 'end_date': '2024-03-01',
         'start_price': '2.1', 'end_price': '3.2'},
        {'kind': 'hline', 'price': '4'},
    ]}]) == [{'kind': 'draw_batch', 'drawings': [
        {'kind': 'hline', 'price': '4', 'origin': 'ai_reference', 'execution_authority': 'none'},
    ]}]


@pytest.mark.parametrize(('mime', 'signature'), [
    ('png', b'\x89PNG\r\n\x1a\n'),
    ('jpeg', b'\xff\xd8\xff'),
    ('webp', b'RIFF\x00\x01\x00\x00WEBP'),
])
def test_chart_image_validation_checks_mime_encoding_and_decoded_byte_limits(mime, signature):
    from gabfin.research.chat import validate_chart_image_data_url

    def data_url(raw, kind=mime):
        return f"data:image/{kind};base64,{base64.b64encode(raw).decode('ascii')}"

    valid = data_url(signature.ljust(16, b'0'))
    assert validate_chart_image_data_url(valid, max_bytes=16) == valid
    for invalid in (
        data_url(signature.ljust(15, b'0')),
        data_url(signature.ljust(17, b'0')),
        data_url(b'X' * 16),
        data_url(signature.ljust(16, b'0'), 'gif'),
        valid + '\n',
        valid.replace('base64,', 'base64,é'),
    ):
        with pytest.raises(ValueError, match='^invalid_chart_image$'):
            validate_chart_image_data_url(invalid, max_bytes=16)
