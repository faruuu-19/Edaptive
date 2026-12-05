import unittest
import numpy as np
from routing import RoutePolicy
from detector import blob,GlassesDetector


class RoutingTests(unittest.TestCase):
    def confirm(self,policy,value,start=0):
        for t in [start,start+.6,start+1.2,start+1.8]:policy.observe(t,value)

    def test_requested_routes(self):
        p=RoutePolicy();self.confirm(p,.99)
        self.assertEqual(p.active,'mediapipe');self.assertTrue(p.ready)
        self.confirm(p,.01,2.4)
        self.assertEqual(p.active,'authors');self.assertTrue(p.ready)

    def test_single_bad_prediction_never_switches(self):
        p=RoutePolicy();self.confirm(p,.99);generation=p.generation
        p.observe(2.1,.01)
        self.assertEqual(p.active,'mediapipe');self.assertFalse(p.ready)
        self.assertEqual(p.generation,generation)

    def test_route_change_invalidates_calibration_generation(self):
        p=RoutePolicy();self.confirm(p,.99);old=p.generation
        self.confirm(p,.01,2.4)
        self.assertGreater(p.generation,old)

    def test_missing_or_ambiguous_detection_is_not_no_glasses(self):
        p=RoutePolicy()
        for i,value in enumerate([None,.5,.6,float('nan')]):
            p.observe(i*.2,value)
            self.assertIsNone(p.active);self.assertFalse(p.ready)
        self.confirm(p,.99,2)
        p.observe(4,None,face=False)
        self.assertFalse(p.ready)

    def test_profile_does_not_change_route(self):
        p=RoutePolicy();self.confirm(p,.99);old=p.generation
        p.observe(2,.01,frontal=False)
        self.assertEqual(p.active,'mediapipe');self.assertEqual(p.generation,old)

    def test_manual_override_and_auto_reset(self):
        p=RoutePolicy();p.manual('glasses');p.observe(0,.01)
        self.assertEqual(p.active,'mediapipe');self.assertTrue(p.ready)
        old=p.generation;p.manual('auto')
        self.assertFalse(p.ready);self.assertGreater(p.generation,old)

    def test_camera_gap_cannot_count_as_stable_evidence(self):
        p=RoutePolicy();p.observe(0,.99);p.observe(10,.99)
        self.assertFalse(p.ready);self.assertIsNone(p.active)

    def test_brief_confidence_dip_retains_confirmed_route_then_expires(self):
        p=RoutePolicy();self.confirm(p,.99);old=p.generation
        p.observe(2.1,.406)
        self.assertTrue(p.ready);self.assertEqual(p.active,'mediapipe')
        for t in [2.6,3.1,3.6,4.1]:p.observe(t,.406)
        self.assertFalse(p.ready);self.assertEqual(p.generation,old)

    def test_strong_opposite_reading_cannot_use_uncertainty_grace(self):
        p=RoutePolicy();self.confirm(p,.99)
        p.observe(2.1,.01);self.assertFalse(p.ready)
        p.observe(2.2,.406);self.assertFalse(p.ready)
        p.observe(2.3,.99);self.assertTrue(p.ready)

    def test_positive_binary_class_routes_to_glasses(self):
        p=RoutePolicy()
        for t in [0,.6,1.2,1.8]:p.observe(t,.99)
        self.assertEqual(p.active,'mediapipe');self.assertTrue(p.ready)


class PreprocessingTests(unittest.TestCase):
    def points(self):
        points=np.full((478,2),50.,np.float32)
        points[33]=[30,40];points[195]=[70,60]
        return points

    def test_eye_roi_rgb_imagenet_preprocessing(self):
        image=np.zeros((100,100,3),np.uint8);image[:,:,2]=255
        result=blob(image,self.points())
        self.assertEqual(result.shape,(1,3,112,112));self.assertEqual(result.dtype,np.float32)
        self.assertAlmostEqual(float(result[0,0,50,50]),(1-.485)/.229,places=5)
        self.assertAlmostEqual(float(result[0,2,50,50]),-.406/.225,places=5)

    def test_invalid_crop_is_not_classified(self):
        with self.assertRaises(ValueError):blob(np.zeros((20,20,3),np.uint8),[30,30,40,40])

    def test_one_binary_logit_is_converted_to_probability(self):
        class Session:
            def run(self,*args):return [np.array([np.log(3.)],np.float32)]
        model=GlassesDetector.__new__(GlassesDetector);model.session=Session();model.input='image'
        score=model.predict(np.zeros((100,100,3),np.uint8),self.points())
        self.assertAlmostEqual(score,.75,places=6)


if __name__=='__main__':unittest.main(verbosity=2)
