import io
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from meikipop.dictionary.customdict import DICT_URL, Dictionary


def dictionary_archive():
    contents = io.BytesIO()
    with zipfile.ZipFile(contents, mode='w') as archive:
        archive.writestr('dictionary.pkl', b'dictionary data')
    return contents.getvalue()


class DictionaryDownloadTests(unittest.TestCase):
    def test_download_uses_requests_and_extracts_dictionary(self):
        response = Mock(content=dictionary_archive())

        with tempfile.TemporaryDirectory() as directory, patch(
            'meikipop.dictionary.customdict.paths',
            SimpleNamespace(data_dir=directory),
        ), patch(
            'meikipop.dictionary.customdict.requests.get',
            return_value=response,
        ) as get:
            downloaded = Dictionary()._download_dictionary()
            extracted_data = Path(directory, 'dictionary.pkl').read_bytes()

        self.assertTrue(downloaded)
        get.assert_called_once_with(DICT_URL, timeout=60)
        response.raise_for_status.assert_called_once_with()
        self.assertEqual(extracted_data, b'dictionary data')


if __name__ == '__main__':
    unittest.main()
