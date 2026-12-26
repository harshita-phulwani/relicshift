      *> Weekly pay with overtime and a progressive tax.
       IDENTIFICATION DIVISION.
       PROGRAM-ID. PAYROLL.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-EMPLOYEE.
           05  WS-GRADE        PIC X.
               88  IS-MANAGER  VALUE "M".
               88  IS-STAFF    VALUE "S" "T".
           05  WS-TENTHS       PIC 9(4).
           05  WS-CENTS        PIC 9(5).
           05  WS-HOURS        PIC 9(3)V9.
           05  WS-RATE         PIC 9(3)V99.
       01  WS-GROSS            PIC 9(6)V99.
       01  WS-EXTRA-HOURS      PIC 9(3)V9.
       01  WS-TAX              PIC 9(6)V99.
       01  WS-NET              PIC S9(6)V99.
       01  WS-NET-OUT          PIC -ZZZ,ZZ9.99.
       PROCEDURE DIVISION.
       MAIN-PARA.
           ACCEPT WS-GRADE.
           ACCEPT WS-TENTHS.
           ACCEPT WS-CENTS.
           DIVIDE WS-TENTHS BY 10 GIVING WS-HOURS.
           DIVIDE WS-CENTS BY 100 GIVING WS-RATE.
           IF NOT IS-MANAGER AND NOT IS-STAFF
               DISPLAY "UNKNOWN GRADE " WS-GRADE
               STOP RUN
           END-IF.
           PERFORM CALC-GROSS.
           PERFORM CALC-TAX.
           SUBTRACT WS-TAX FROM WS-GROSS GIVING WS-NET.
           MOVE WS-NET TO WS-NET-OUT.
           DISPLAY "GROSS " WS-GROSS " TAX " WS-TAX.
           DISPLAY "NET " WS-NET-OUT.
           STOP RUN.
       CALC-GROSS.
           IF WS-HOURS > 40 AND IS-STAFF
               SUBTRACT 40 FROM WS-HOURS GIVING WS-EXTRA-HOURS
               COMPUTE WS-GROSS ROUNDED = 40 * WS-RATE
                   + WS-EXTRA-HOURS * WS-RATE * 1.5
           ELSE
               MULTIPLY WS-HOURS BY WS-RATE GIVING WS-GROSS ROUNDED
           END-IF.
       CALC-TAX.
           EVALUATE TRUE
               WHEN WS-GROSS <= 200
                   MOVE ZERO TO WS-TAX
               WHEN WS-GROSS <= 1000
                   COMPUTE WS-TAX = (WS-GROSS - 200) * 0.15
               WHEN OTHER
                   COMPUTE WS-TAX = 120 + (WS-GROSS - 1000) * 0.32
           END-EVALUATE.
