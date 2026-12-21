import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / 'scripts'))
import publisher
from formatter import parse_post_file


class TestPostVideo(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.queue = self.root / 'queue'
        media = self.queue / 'media'
        media.mkdir(parents=True)
        self.video = media / 'clip.mp4'
        self.photo = media / 'photo.png'
        self.video.write_bytes(b'mp4-fixture')
        self.photo.write_bytes(b'photo-fixture')
        self.client = Mock()
        for n, method in enumerate(('send_photo', 'send_video', 'send_message'), start=10):
            getattr(self.client, method).return_value = {'result': {'message_id': n}}
        repo = patch.multiple(publisher, REPO_ROOT=self.root, QUEUE_DIR=self.queue, FAILED_DIR=self.root / 'failed')
        repo.start()
        self.addCleanup(repo.stop)

    def post(self, body='**Arabic prompt**', video='queue/media/clip.mp4'):
        return f'---\nimage: queue/media/photo.png\nvideo: {video}\n---\n{body}'

    def test_caption_moves_to_video(self):
        parsed = parse_post_file(self.post())
        self.assertEqual(parsed.metadata.video, 'queue/media/clip.mp4')
        self.assertEqual(publisher.publish_single_post(self.client, '@test', parsed), [10, 11])
        self.assertEqual([call[0] for call in self.client.method_calls], ['send_photo', 'send_video'])
        self.assertEqual(self.client.send_video.call_args.kwargs['caption'], '<b>Arabic prompt</b>')
        self.assertEqual(self.client.send_video.call_args.kwargs['video'], self.video)

    def test_long_text_is_sent_after_both_media(self):
        parsed = parse_post_file(self.post('a' * 1100))
        self.assertEqual(publisher.publish_single_post(self.client, '@test', parsed), [10, 11, 12])
        self.assertIsNone(self.client.send_video.call_args.kwargs['caption'])

    def test_missing_or_unsafe_video_fails_before_sending_photo(self):
        for name in ('queue/media/missing.mp4', 'queue/media/photo.png', '../clip.mp4'):
            with self.subTest(name=name), self.assertRaises((ValueError, FileNotFoundError)):
                publisher.publish_single_post(self.client, '@test', parse_post_file(self.post(video=name)))
        self.client.send_photo.assert_not_called()

    def test_send_video_multipart(self):
        client = publisher.TelegramClient('fixture')
        with patch.object(client, '_request_multipart') as wire:
            client.send_video('@test', self.video, caption='Caption', parse_mode='HTML')
            method, fields, file_field, path = wire.call_args.args
            self.assertEqual((method, file_field, path), ('sendVideo', 'video', self.video))
            self.assertEqual((fields['caption'], fields['parse_mode'], fields['supports_streaming']), ('Caption', 'HTML', 'true'))

    def test_success_cleans_assets_and_failure_records_partial_send(self):
        post = self.queue / 'test.md'
        post.write_text(self.post())
        with (
            patch.object(publisher, 'TelegramClient', return_value=self.client),
            patch.object(publisher, 'list_queue_files', return_value=[post]),
            patch.object(publisher, 'append_log') as log,
            patch.object(publisher.time, 'sleep'),
            patch.dict(os.environ, {'DRY_RUN': 'false', 'TELEGRAM_BOT_TOKEN': 'fixture', 'TELEGRAM_CHANNEL_ID': '@test', 'GITHUB_STEP_SUMMARY': ''}),
        ):
            self.client.send_video.side_effect = RuntimeError('fixture rejected')
            self.assertEqual(publisher.main(), 1)
            self.assertEqual(log.call_args.args[0]['message_ids'], [10])
            self.assertTrue(self.photo.exists() and self.video.exists())
            self.assertFalse(post.exists())
            self.client.send_video.side_effect = None
            post.write_text(self.post())
            self.assertEqual(publisher.main(), 0)
            self.assertEqual(log.call_args.args[0]['message_ids'], [10, 11])
            self.assertFalse(self.photo.exists() or self.video.exists() or post.exists())
