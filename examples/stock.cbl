      *> Stock levels in a table, with size errors and reordering.
       IDENTIFICATION DIVISION.
       PROGRAM-ID. STOCK.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-TABLE.
           05  WS-QTY        PIC 9(3) OCCURS 5 TIMES.
       01  WS-I              PIC 9(2).
       01  WS-CODE           PIC X(3).
       01  WS-AMOUNT         PIC 9(3).
       01  WS-TOTAL          PIC 9(5) VALUE 0.
       01  WS-LOW-COUNT      PIC 9(2) VALUE 0.
       01  WS-AVERAGE        PIC 9(3)V99.
       01  WS-CASES          PIC 9(3).
       01  WS-LOOSE          PIC 9(3).
       PROCEDURE DIVISION.
       MAIN-PARA.
           PERFORM VARYING WS-I FROM 1 BY 1 UNTIL WS-I > 5
               MOVE 100 TO WS-QTY(WS-I)
           END-PERFORM.
           PERFORM ONE-MOVEMENT 6 TIMES.
           PERFORM VARYING WS-I FROM 1 BY 1 UNTIL WS-I > 5
               ADD WS-QTY(WS-I) TO WS-TOTAL
               IF WS-QTY(WS-I) < 20
                   ADD 1 TO WS-LOW-COUNT
                   DISPLAY "REORDER ITEM " WS-I
               END-IF
           END-PERFORM.
           DIVIDE WS-TOTAL BY 5 GIVING WS-AVERAGE.
           DIVIDE WS-TOTAL BY 12 GIVING WS-CASES
               REMAINDER WS-LOOSE.
           DISPLAY "TOTAL " WS-TOTAL " AVERAGE " WS-AVERAGE.
           DISPLAY "CASES " WS-CASES " LOOSE " WS-LOOSE
               " LOW " WS-LOW-COUNT.
           STOP RUN.
       ONE-MOVEMENT.
           ACCEPT WS-CODE.
           ACCEPT WS-I.
           ACCEPT WS-AMOUNT.
           IF WS-I < 1 OR WS-I > 5
               DISPLAY "NO SUCH ITEM " WS-I
           ELSE
               EVALUATE WS-CODE
                   WHEN "IN"
                       ADD WS-AMOUNT TO WS-QTY(WS-I)
                           ON SIZE ERROR
                               DISPLAY "SHELF FULL " WS-I
                       END-ADD
                   WHEN "OUT"
                       IF WS-AMOUNT > WS-QTY(WS-I)
                           DISPLAY "NOT ENOUGH " WS-QTY(WS-I)
                       ELSE
                           SUBTRACT WS-AMOUNT FROM WS-QTY(WS-I)
                       END-IF
                   WHEN OTHER
                       DISPLAY "BAD CODE " WS-CODE
               END-EVALUATE
           END-IF.
