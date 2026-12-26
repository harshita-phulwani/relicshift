      *> Loan schedule: interest each month until it is paid off.
       IDENTIFICATION DIVISION.
       PROGRAM-ID. LOAN.
       DATA DIVISION.
       WORKING-STORAGE SECTION.
       01  WS-CENTS         PIC 9(9).
       01  WS-BALANCE       PIC 9(7)V99.
       01  WS-YEARLY-RATE   PIC 9(2)V99.
       01  WS-PAYMENT       PIC 9(5)V99.
       01  WS-INTEREST      PIC 9(7)V99.
       01  WS-PAID          PIC 9(9)V99 VALUE 0.
       01  WS-MONTH         PIC 9(3) VALUE 0.
       PROCEDURE DIVISION.
       MAIN-PARA.
           ACCEPT WS-CENTS.
           DIVIDE WS-CENTS BY 100 GIVING WS-BALANCE.
           ACCEPT WS-CENTS.
           DIVIDE WS-CENTS BY 100 GIVING WS-YEARLY-RATE.
           ACCEPT WS-CENTS.
           DIVIDE WS-CENTS BY 100 GIVING WS-PAYMENT.
           PERFORM MONTHLY-STEP
               UNTIL WS-BALANCE = 0 OR WS-MONTH >= 24.
           DISPLAY "MONTHS " WS-MONTH " PAID " WS-PAID.
           IF WS-BALANCE > 0
               DISPLAY "STILL OWED " WS-BALANCE
           END-IF.
           STOP RUN.
       MONTHLY-STEP.
           ADD 1 TO WS-MONTH.
           COMPUTE WS-INTEREST ROUNDED =
               WS-BALANCE * WS-YEARLY-RATE / 1200.
           ADD WS-INTEREST TO WS-BALANCE.
           IF WS-PAYMENT >= WS-BALANCE
               ADD WS-BALANCE TO WS-PAID
               MOVE 0 TO WS-BALANCE
           ELSE
               ADD WS-PAYMENT TO WS-PAID
               SUBTRACT WS-PAYMENT FROM WS-BALANCE
           END-IF.
