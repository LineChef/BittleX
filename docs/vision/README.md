# Camera and vision

G2's camera, how his pictures are read, and how picture data is captured for a detection model. The runtime code is `pi_pipeline/vision/`.

![Front view of G2 on the calibrator stand with the Petoi camera module at the head](../assets/camera-head-front.jpg "The camera module on an earlier build, at the head; it now rides on the claw.")

![Side view of G2 on the calibrator stand with the Petoi camera module at the head](../assets/camera-head-side.jpg "The camera module on an earlier build, side view.")

- [How recognition works](how-recognition-works.md): how G2 recognises walls, the ball, the puck, the tub and household objects, with distances, limits and how the readings are checked.
- [Finder map](finder-map.md): the Pi's colour finders, their passes, deciding constants and measured limits; read before changing a finder.
- [Picture library](picture-library.md): where each picture goes, which folder holds what, the review page (`g2pics`) and the cleanup. Pictures stay local; the repository holds none.
- [Detection layer](detection-layer.md): the camera module: its one model slot, serial protocol and quirks, restarts, measured detector numbers, the exposure lift and the mount orientation.
- [Person recognition](person-recognition.md): recognising household members and the "G2, meet X" enrollment flow (held behind the vision flag).

### Capturing data and models

- [Vision model training](../guides/train-vision-model.md): start here for a model: capture, curate, train and deploy, and why the frozen camera firmware limits which models run.
- [Capture checklist](capture-checklist.md): the routine for every capture session.
- [Downloaded models](downloaded-models.md): models downloaded from the internet (kept outside the repository), with source, size, SHA-256 and what was checked.
