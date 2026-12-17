import base64
from io import BytesIO
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile

import pymupdf
from fastapi.testclient import TestClient
from PIL import Image

from main import app
from metadata import listing


class PocketPressTests(unittest.TestCase):
    client = TestClient(app)

    def test_exports(self):
        for layout in ['manuscript','fixed']:
            with self.subTest(layout=layout):
                file = {'file': ('a.pdf', self.client.get('/api/sample/'+layout).content)}
                result = self.client.post('/api/extract', files=file, data={'layout':layout}).json()
                self.assertEqual(result['pages'], 3)
                self.assertEqual(len(result['listing']['keywords']), 7)
                self.assertIn('Mina', result['listing']['description'])
                data = dict(title=result['title'],author='Test Writer')
                if layout=='fixed':
                    response=self.client.post('/api/fixed',files=file,data=data)
                else:
                    import json
                    data['chapters']=result['chapters']
                    response=self.client.post('/api/illustrated',files=file,data={'manuscript':json.dumps(data)})
                self.assertEqual(response.status_code,200)
                book=ZipFile(BytesIO(base64.b64decode(response.json()['epub'])))
                self.assertIsNone(book.testzip())
                self.assertEqual(book.read('EPUB/cover.jpg'),base64.b64decode(response.json()['cover']))
                self.assertEqual(Image.open(BytesIO(book.read('EPUB/cover.jpg'))).size,(1600,2560))
                for path in book.namelist():
                    if path.endswith(('.xhtml','.opf','.ncx')):
                        ElementTree.fromstring(book.read(path))
                self.assertIn(b'>paginated<',book.read('EPUB/content.opf'))
                self.assertEqual(b'>pre-paginated<' in book.read('EPUB/content.opf'), layout=='fixed')

    def test_no_text(self):
        with pymupdf.open() as pdf:
            pdf.new_page()
            files={'file':('blank.pdf',pdf.tobytes())}
        self.assertEqual(self.client.post('/api/extract',files=files).status_code,422)
        data=self.client.post('/api/extract',files=files,data={'layout':'fixed'}).json()
        self.assertTrue(data['listing']['sparse'])
        self.assertFalse(data['listing']['keywords'])

    def test_invalid(self):
        for data,status in [(b'invalid',400),(b'x'*4000001,413)]:
            self.assertEqual(self.client.post('/api/extract',files={'file':('test.pdf',data)}).status_code,status)

    def test_subject(self):
        info=listing('A primer', 'Packet switching, transport layer and network security. IPv4, IPv6 and TCP protocols.')
        self.assertIn('Networking',info['categories'][0])
        self.assertIn('transport layer',info['description'])
        self.assertTrue(all(len(k)<=50 for k in info['keywords']))

class ListingTests(unittest.TestCase):
    def test_ai_and_fallback(self):
        from unittest.mock import patch
        import json
        from ai_listing import draft
        text = "The lantern dimmed. A young girl must cross the marsh to save the village. " * 200
        with patch.dict("os.environ", {"XAI_API_KEY":"xai-fake-test-key","GROQ_API_KEY":"","GEMINI_API_KEY":""}), patch("ai_listing._slot",return_value=True), patch("ai_listing.http.client.HTTPSConnection") as http:
            self.assertEqual(draft("Story",text)["source"],"local")
            http.assert_not_called()
            response=http.return_value.getresponse.return_value
            response.status=200
            expected={"keywords":["magic lantern","magic lantern","young adventurer"],
                      "categories":["Fantasy"],"description":"A young girl must cross the marsh to save her village."}
            response.read.return_value=json.dumps({"output":[{"type":"message","content":[{"type":"output_text","text":json.dumps(expected)}]}]}).encode()
            out=draft("Story",text,True)
            self.assertEqual(out["source"],"Grok")
            self.assertEqual(len(out["keywords"]),2)
            body=json.loads(http.return_value.request.call_args.args[2])
            self.assertFalse(body["store"])
            self.assertLessEqual(sum(map(len,json.loads(body['input'][1]['content'])['excerpts'])),6000)
            for status,source in [(429,"limit"),(503,"capacity"),(403,"access")]:
                response.status=status
                self.assertEqual(draft("Story",text,True)["source"],source)
            response.status=200
            response.read.return_value=b'{}'
            self.assertEqual(draft("Story",text,True)["source"],"unavailable")

    def test_gemini_priority_and_privacy(self):
        import json
        from unittest.mock import patch
        from ai_listing import draft
        sample = {"keywords":["magical quest"],"categories":["Fantasy"],"description":"A brave child goes on a magical quest."}
        with patch.dict("os.environ",{"GEMINI_API_KEY":"test-secret","XAI_API_KEY":"xai-unused"}), patch('ai_listing._slot',return_value=True), patch('ai_listing.http.client.HTTPSConnection') as http:
            response = http.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = json.dumps({"candidates":[{"content":{"parts":[{"text":json.dumps(sample)}]}}]}).encode()
            out=draft("Story","Once upon a time there lived a girl. "*500,True)
            self.assertEqual(out["source"], "Gemini")
            http.assert_called_once_with("generativelanguage.googleapis.com",timeout=14)
            method,path,body,headers=http.return_value.request.call_args.args
            self.assertEqual(headers["x-goog-api-key"],"test-secret")
            self.assertNotIn("test-secret",path+body.decode()+str(out))
            self.assertNotIn("Authorization",headers)
            excerpts=json.loads(json.loads(body)["contents"][0]["parts"][0]["text"])["excerpts"]
            self.assertLessEqual(sum(map(len,excerpts)),6000)
            response.status=429
            self.assertEqual(draft("Story","One two three four five six",True)["source"],"limit")
