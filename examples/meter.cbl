      *> Electricity bill with bands, a minimum charge and credits.
       IDENTIFICATION DIVISION.
       PROGRAM-ID. METER.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       77  WS-PREVIOUS      PIC 9(5).
       77  WS-CURRENT       PIC 9(5).
       77  WS-UNITS         PIC S9(6).
       77  WS-FEE           PIC 9(5).
       77  WS-CREDIT        PIC 9(5).
       77  WS-ADJUST        PIC S9(3)V99.
       77  WS-BILL          PIC S9(6)V99.
       77  WS-TYPE          PIC X(4).
       PROCEDURE DIVISION.
       MAIN-PARA.
           ACCEPT WS-TYPE.
           ACCEPT WS-PREVIOUS.
           ACCEPT WS-CURRENT.
           ACCEPT WS-FEE.
           ACCEPT WS-CREDIT.
           COMPUTE WS-ADJUST = (WS-FEE - WS-CREDIT) / 100.
           COMPUTE WS-UNITS = WS-CURRENT - WS-PREVIOUS.
           IF WS-UNITS IS LESS THAN 0
               ADD 100000 TO WS-UNITS
               DISPLAY "METER ROLLED OVER"
           END-IF.
           EVALUATE WS-UNITS
               WHEN 0 THRU 100
                   COMPUTE WS-BILL = WS-UNITS * 1.25
               WHEN 101 THRU 500
                   COMPUTE WS-BILL = 125 + (WS-UNITS - 100) * 2.4
               WHEN OTHER
                   COMPUTE WS-BILL = 1085 + (WS-UNITS - 500) * 3.75
           END-EVALUATE.
           IF WS-TYPE = "SHOP" OR WS-TYPE = "MILL"
               COMPUTE WS-BILL ROUNDED = WS-BILL * 1.185
           END-IF.
           ADD WS-ADJUST TO WS-BILL ROUNDED.
           IF WS-BILL < 50 AND WS-BILL > -10
               MOVE 50 TO WS-BILL
           END-IF.
           DISPLAY "UNITS " WS-UNITS " BILL " WS-BILL.
           STOP RUN.
