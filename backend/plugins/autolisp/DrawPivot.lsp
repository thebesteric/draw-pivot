;;; Draw Pivot for full AutoCAD on macOS and Windows.
;;; DP1 is data only. No eval, load, ActiveX or Visual LISP is used.

(defun dp:split (s / i start words)
  (setq i 1 start 1)
  (while (<= i (strlen s))
    (if (= " " (substr s i 1))
      (setq words (cons (substr s start (- i start)) words) start (1+ i)))
    (setq i (1+ i)))
  (reverse (cons (substr s start) words)))

(defun dp:number (s / v)
  (if (and (> (strlen s) 0) (<= (strlen s) 18)
           (not (wcmatch s "*[~0-9.-]*"))
           (setq v (distof s 2)) (<= (abs v) 1000000000.0))
    v))

(defun dp:record (s / fields kind xy)
  (if (and s (< (strlen s) 200)
           (setq fields (dp:split s) kind (car fields))
           (or (and (= kind "W") (= (length fields) 9))
               (and (= kind "D") (= (length fields) 7)))
           (setq xy (mapcar 'dp:number (cdr fields)))
           (not (member nil xy)))
    (cons kind xy)))

(defun dp:parse (file / line fields n ops op)
  (if (and (setq line (read-line file))
           (setq fields (dp:split line))
           (= (length fields) 2) (= (car fields) "DP1")
           (setq n (atoi (cadr fields)))
           (= (itoa n) (cadr fields)) (<= 1 n 5000))
    (progn
      (while (and (< (length ops) n) (setq op (dp:record (read-line file))))
        (setq ops (cons op ops)))
      (if (and (= n (length ops)) (not (read-line file))) (reverse ops)))))

(defun dp:layer (name)
  (entmake (list '(0 . "LAYER") '(100 . "AcDbSymbolTableRecord")
                 '(100 . "AcDbLayerTableRecord") (cons 2 name)
                 '(70 . 0) '(62 . 7) '(6 . "Continuous"))))

(defun dp:point (xy i)
  (list (nth i xy) (nth (1+ i) xy) 0.0))

(defun dp:draw (op / xy old lastdim)
  (setq xy (cdr op))
  (if (= (car op) "W")
    (entmake
      (append
        '((0 . "LWPOLYLINE") (100 . "AcDbEntity") (8 . "DP-WALL")
          (100 . "AcDbPolyline") (90 . 4) (70 . 1))
        (mapcar '(lambda (i) (list 10 (nth i xy) (nth (1+ i) xy))) '(0 2 4 6))))
    (progn
      (setq old (entlast))
      (command-s "_.DIMALIGNED" "_non" (dp:point xy 0)
                 "_non" (dp:point xy 2) "_non" (dp:point xy 4))
      (and (setq lastdim (entlast)) (not (equal old lastdim))
           (= "DIMENSION" (cdr (assoc 0 (entget lastdim))))
           (= "DP-DIM" (cdr (assoc 8 (entget lastdim))))))))

(defun c:DPDRAW (/ *error* name plan file ops active changed saved ok)
  (defun *error* (msg)
    (if file (close file))
    (if saved (setvar "DIMLAYER" saved))
    (if active
      (progn
        (command-s "_.UNDO" "_End")
        (if changed (command-s "_.U"))))
    (princ (strcat "\nDraw Pivot stopped: " msg))
    (princ))
  (setq name (getvar "DWGNAME"))
  (cond
    ((not (and (= (strlen name) 39) (wcmatch (strcase name) "DP-*.DWG")))
      (princ "\nOpen the dp-*.dwg working copy first."))
    ((/= 4 (getvar "INSUNITS")) (princ "\nExpected INSUNITS=4 (mm)."))
    ((or (/= 1 (getvar "TILEMODE")) (/= 1 (getvar "WORLDUCS")))
      (princ "\nSwitch to Model and World UCS first."))
    ((/= 1 (logand (getvar "UNDOCTL") 11))
      (princ "\nEnable full UNDO, and close any current UNDO group first."))
    ((or (tblsearch "LAYER" "DP-WALL") (tblsearch "LAYER" "DP-DIM"))
      (princ "\nReserved layers already exist. Use a fresh working copy."))
    (T
      (setq plan (strcat (getvar "DWGPREFIX") (substr name 1 35) ".dpp"))
      (if (setq file (open plan "r"))
        (progn (setq ops (dp:parse file)) (close file) (setq file nil)))
      (if (not ops)
        (princ "\nMissing or invalid DP1 plan. No changes made.")
        (progn
          (command-s "_.UNDO" "_Begin")
          (setq active T changed (dp:layer "DP-WALL"))
          (setq ok (and changed (dp:layer "DP-DIM")))
          (if ok
            (progn
              (setq saved (getvar "DIMLAYER"))
              (setvar "DIMLAYER" "DP-DIM")
              (foreach op ops (if ok (setq ok (dp:draw op))))
              (setvar "DIMLAYER" saved)
              (setq saved nil)))
          (command-s "_.UNDO" "_End")
          (setq active nil)
          (if ok
            (princ (strcat "\nDraw Pivot: " (itoa (length ops))
                           " objects created. Review and SAVE, or U to undo."))
            (progn
              (if changed (command-s "_.U"))
              (princ "\nDrawing failed. Check the working copy before saving.")))))))
  (princ))

;;; A Connector job needs an explicit decision. Never publish an unsaved drawing.
(defun dp:decision (decision / dir file)
  (setq dir (getvar "DWGPREFIX"))
  (cond
    ((or (not (wcmatch (strcase (getvar "DWGNAME")) "DP-*.DWG"))
         (not (findfile (strcat dir "connector.job"))))
      (princ "\nOpen a Connector working copy first."))
    ((and (= decision "send")
          (or (/= 0 (getvar "DBMOD")) (not (tblsearch "LAYER" "DP-WALL"))
              (not (tblsearch "LAYER" "DP-DIM"))))
      (princ "\nRun DPDRAW, review the drawing and QSAVE before sending."))
    ((findfile (strcat dir "decision.txt")) (princ "\nDecision already recorded."))
    ((setq file (open (strcat dir "decision.txt") "w"))
      (write-line decision file) (close file)
      (princ "\nDecision recorded for Draw Pivot Connector."))
    (T (princ "\nCannot write decision file.")))
  (princ))

(defun c:DPSEND () (dp:decision "send"))
(defun c:DPREJECT () (dp:decision "reject"))

(princ "\nDraw Pivot loaded. Run DPDRAW in your working copy.")
(princ)
